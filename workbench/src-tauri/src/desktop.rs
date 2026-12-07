use std::{path::PathBuf, sync::Arc, time::Duration};

use parking_lot::Mutex;
use serde::{Deserialize, Serialize};
use tauri::{AppHandle, Manager, State};
use tauri_plugin_opener::OpenerExt;

use crate::{
    channel::{self, DeviceClient, DisabledReceipt, Handshake, PolicySnapshot},
    error::{WbError, WbFailure, WbResult},
    executor::{Cancellation, Executor},
    identity::{ActivationState, CsrInfo, IdentityStore},
};

#[derive(Clone, Serialize)]
#[serde(tag = "screen", rename_all = "snake_case")]
enum Screen {
    Activation { pending: bool },
    Login { message: Option<String> },
    Connecting,
    Ready { policy: PolicySnapshot },
    Offline { message: String },
    Upgrade { min_version: String, upgrade_url: Option<String> },
    Disabled,
}

struct Desktop {
    store: Mutex<IdentityStore>,
    screen: Arc<Mutex<Screen>>,
    receipt: Mutex<Option<Arc<DeviceClient>>>,
    receipt_path: PathBuf,
}

#[derive(Deserialize)]
struct IssuedCertificate {
    id: String,
    tenant_id: String,
    user_id: String,
    certificate_pem: String,
    ca_certificate_pem: String,
}

fn screen_for(store: &IdentityStore) -> WbResult<Screen> {
    Ok(match store.state()? {
        ActivationState::NotActivated => Screen::Activation { pending: false },
        ActivationState::Pending => Screen::Activation { pending: true },
        ActivationState::Activated => Screen::Login { message: None },
    })
}

#[tauri::command]
fn snapshot(desktop: State<'_, Desktop>) -> Screen {
    desktop.screen.lock().clone()
}

#[tauri::command]
fn create_request(desktop: State<'_, Desktop>, name: &str) -> Result<CsrInfo, WbFailure> {
    let request = desktop.store.lock().create_csr(name).map_err(failure)?;
    *desktop.screen.lock() = Screen::Activation { pending: true };
    Ok(request)
}

#[tauri::command]
fn install_certificate(desktop: State<'_, Desktop>, certificate: IssuedCertificate) -> Result<(), WbFailure> {
    if [&certificate.id, &certificate.tenant_id, &certificate.user_id].iter().any(|id| uuid::Uuid::parse_str(id).is_err()) {
        return Err(failure(WbError::validation("签发结果中的设备、企业或用户编号无效")));
    }
    let store = desktop.store.lock();
    store.activate(&certificate.certificate_pem, &certificate.ca_certificate_pem,
        &certificate.id, &certificate.tenant_id, &certificate.user_id).map_err(failure)?;
    *desktop.screen.lock() = screen_for(&store).map_err(failure)?;
    Ok(())
}

/// Sign in through the device domain, then use its short-lived proof for mutual TLS.
#[tauri::command]
async fn connect(
    desktop: State<'_, Desktop>, origin: String, email: String, password: String, mfa_code: Option<String>,
) -> Result<(), WbFailure> {
    let origin = channel::parse_origin(&origin).map_err(failure)?;
    let client = Arc::new(DeviceClient::new(origin, &desktop.store.lock()).map_err(failure)?);
    {
        let mut screen = desktop.screen.lock();
        if !matches!(*screen, Screen::Login { .. } | Screen::Disabled | Screen::Upgrade { .. }) {
            return Err(failure(WbError::validation("设备连接已建立或正在建立")));
        }
        *screen = Screen::Connecting;
    }
    let login = client.login(&email, &password, mfa_code.as_deref()).await;
    drop((password, mfa_code));
    let login_proof = match login {
        Ok(proof) => proof,
        Err(error) => {
            *desktop.screen.lock() = Screen::Login { message: Some(error.to_string()) };
            return Err(failure(error));
        }
    };
    let handshake = client.handshake(&login_proof).await;
    match handshake {
        Ok(Handshake::Allow { channel_token, .. }) => {
            let screen = desktop.screen.clone();
            *desktop.receipt.lock() = Some(client.clone());
            tauri::async_runtime::spawn(async move {
                supervise(client, login_proof, channel_token, screen, Arc::new(Executor::new())).await;
            });
            Ok(())
        }
        Ok(Handshake::UpgradeRequired { min_version, upgrade_url }) => {
            *desktop.screen.lock() = Screen::Upgrade { min_version, upgrade_url };
            Ok(())
        }
        Err(error) if error.code() == "device.revoked" => {
            *desktop.receipt.lock() = Some(client);
            *desktop.screen.lock() = Screen::Disabled;
            Ok(())
        }
        Err(error) => {
            *desktop.screen.lock() = Screen::Login { message: Some(error.to_string()) };
            Err(failure(error))
        }
    }
}

async fn supervise(
    client: Arc<DeviceClient>, login_proof: String, mut token: String, screen: Arc<Mutex<Screen>>, executor: Arc<Executor>,
) {
    loop {
        let error = monitor(&client, &token, &screen, &executor).await;
        if error.is_unauthorized() {
            *screen.lock() = Screen::Disabled;
            return;
        }
        // Discard the old grant before trying again; never poll or reconnect a socket with it.
        token.clear();
        *screen.lock() = Screen::Offline { message: error.to_string() };
        loop {
            tokio::time::sleep(channel::POLL_INTERVAL).await;
            match client.handshake(&login_proof).await {
                Ok(Handshake::Allow { channel_token, .. }) => {
                    token = channel_token;
                    break;
                }
                Ok(Handshake::UpgradeRequired { min_version, upgrade_url }) => {
                    *screen.lock() = Screen::Upgrade { min_version, upgrade_url };
                    return;
                }
                Err(error) if error.code() == "device.revoked" => {
                    *screen.lock() = Screen::Disabled;
                    return;
                }
                Err(error) if error.code() == "wb.network" || error.status() >= 500 => continue,
                Err(error) => {
                    *screen.lock() = Screen::Login { message: Some(error.to_string()) };
                    return;
                }
            }
        }
    }
}

async fn monitor(client: &DeviceClient, token: &str, screen: &Mutex<Screen>, executor: &Arc<Executor>) -> WbError {
    let polling = async {
        loop {
            let policy = client.poll(token).await?;
            *screen.lock() = Screen::Ready { policy };
            tokio::time::sleep(channel::POLL_INTERVAL).await;
        }
    };
    let cancellation = Cancellation::default();
    let socket = client.wait_for_revocation(token);
    let worker = crate::task_worker::run(client, token, &cancellation, executor);
    tokio::pin!(socket, worker);
    let (result, socket_finished, worker_finished) = tokio::select! {
        result = &mut socket => (result, true, false),
        result = polling => (result, false, false),
        result = &mut worker => (result, false, true),
    };
    cancellation.cancel();
    let error = result.expect_err("workers finish only on error until cancelled");
    // Keep an already-polled socket alive briefly so the server can record its revocation close.
    let audit_close = async {
        if !socket_finished && error.is_unauthorized() {
            let _ = tokio::time::timeout(Duration::from_secs(2), &mut socket).await;
        }
    };
    let drain_worker = async {
        if !worker_finished {
            let _ = worker.await;
        }
    };
    tokio::join!(drain_worker, audit_close);
    error
}

#[tauri::command]
fn open_download(app: AppHandle, desktop: State<'_, Desktop>, url: &str) -> Result<(), WbFailure> {
    match &*desktop.screen.lock() {
        Screen::Upgrade { upgrade_url: Some(expected), .. } if expected == url => {}
        _ => return Err(failure(WbError::validation("没有可用的升级下载"))),
    }
    let parsed = url::Url::parse(url).map_err(|error| failure(WbError::validation(error.to_string())))?;
    if parsed.scheme() != "https" || parsed.host().is_none() || !parsed.username().is_empty() || parsed.password().is_some() {
        return Err(failure(WbError::validation("升级地址需要 HTTPS")));
    }
    app.opener().open_url(url, None::<&str>).map_err(|error| failure(WbError::network("打开升级下载", error)))
}

#[derive(Serialize, Deserialize)]
struct PendingReceipt {
    origin: String,
    receipt: DisabledReceipt,
}

#[tauri::command]
fn disabled_page_shown(desktop: State<'_, Desktop>) -> Result<(), WbFailure> {
    if !matches!(*desktop.screen.lock(), Screen::Disabled) {
        return Ok(());
    }
    let mut source = desktop.receipt.lock();
    let Some(client) = source.as_ref() else { return Ok(()) };
    let pending = PendingReceipt {
        origin: client.origin().to_string(),
        receipt: DisabledReceipt {
            device_id: client.identity.device_id.clone(),
            disabled_at: time::OffsetDateTime::now_utc()
                .format(&time::format_description::well_known::Rfc3339)
                .map_err(|error| failure(WbError::storage("记录停用时间", error)))?,
        },
    };
    let file = tempfile::NamedTempFile::new_in(desktop.receipt_path.parent().expect("receipt directory"))
        .map_err(|error| failure(WbError::storage("创建停用回执", error)))?;
    serde_json::to_writer(file.as_file(), &pending)
        .map_err(|error| failure(WbError::storage("保存停用回执", error)))?;
    file.as_file().sync_all().map_err(|error| failure(WbError::storage("保存停用回执", error)))?;
    file.persist(&desktop.receipt_path).map_err(|error| failure(WbError::storage("保存停用回执", error)))?;
    let client = source.take().expect("receipt source is held by the current command");
    report(client, pending, desktop.receipt_path.clone());
    Ok(())
}

fn report(client: Arc<DeviceClient>, pending: PendingReceipt, path: PathBuf) {
    tauri::async_runtime::spawn(async move {
        let mut delay = Duration::from_secs(1);
        loop {
            let result = client.report_disabled(&pending.receipt).await;
            match result {
                Ok(()) => break,
                Err(error) if matches!(error.status(), 401 | 403 | 404 | 422) => break,
                Err(error) => log::warn!("停用回执待重试：{}", error.code()),
            }
            tokio::time::sleep(delay).await;
            delay = (delay * 2).min(Duration::from_secs(60));
        }
        // A later session may have persisted a newer receipt while this request was in flight.
        let current = std::fs::read(&path).ok().and_then(|data| serde_json::from_slice::<PendingReceipt>(&data).ok());
        if current.is_some_and(|item| item.receipt.disabled_at == pending.receipt.disabled_at) {
            let _ = std::fs::remove_file(path);
        }
    });
}

fn failure(error: WbError) -> WbFailure {
    (&error).into()
}

pub fn run() -> tauri::Result<()> {
    tauri::Builder::default()
        .plugin(tauri_plugin_opener::init())
        .setup(|app| {
            let root = crate::keyring::data_dir();
            let store = IdentityStore::open(&root)?;
            let mut screen = screen_for(&store)?;
            let receipt_path = root.join("disabled-receipt.json");
            if let Ok(data) = std::fs::read(&receipt_path) {
                if let Ok(pending) = serde_json::from_slice::<PendingReceipt>(&data) {
                    if let Ok(client) = channel::parse_origin(&pending.origin)
                        .and_then(|origin| DeviceClient::new(origin, &store))
                    {
                        if client.identity.device_id == pending.receipt.device_id {
                            screen = Screen::Disabled;
                            report(Arc::new(client), pending, receipt_path.clone());
                        }
                    }
                }
            }
            app.manage(Desktop {
                store: Mutex::new(store),
                screen: Arc::new(Mutex::new(screen)),
                receipt: Mutex::new(None),
                receipt_path,
            });
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![snapshot, create_request, install_certificate, connect, disabled_page_shown, open_download])
        .run(tauri::generate_context!())
}

#[cfg(test)]
#[path = "desktop_e2e.rs"]
mod e2e;
