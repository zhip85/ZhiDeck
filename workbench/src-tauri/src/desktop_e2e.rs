//! Runs the production monitor through an isolated BeeWork API and Caddy TLS proxy.
//! Opt in only with a disposable tenant, local proxy and access log.
use std::{env, fs};

use reqwest::{Client, RequestBuilder};
use serde_json::{json, Value};
use time::{format_description::well_known::Rfc3339, OffsetDateTime};

use super::*;

fn setting(name: &str) -> String {
    env::var(name).unwrap_or_else(|_| panic!("missing {name}"))
}

async fn json_response(request: RequestBuilder) -> Value {
    request.send().await.unwrap().error_for_status().unwrap().json().await.unwrap()
}

struct PortalSession {
    cookies: String,
    csrf: String,
    user: Value,
}

impl PortalSession {
    async fn login(http: &Client, portal: &str, email: &str, password: &str) -> Self {
        let response = http.post(format!("{portal}/api/v1/auth/login"))
            .json(&json!({ "email": email, "password": password }))
            .send().await.unwrap().error_for_status().unwrap();
        let cookies: Vec<_> = response.headers().get_all("set-cookie").iter()
            .map(|value| value.to_str().unwrap().split(';').next().unwrap().to_string()).collect();
        let csrf = cookies.iter().find_map(|cookie| cookie.strip_prefix("zhideck_csrf=")).unwrap().to_string();
        Self { cookies: cookies.join("; "), csrf, user: response.json().await.unwrap() }
    }

    fn authorize(&self, request: RequestBuilder, tenant: &str) -> RequestBuilder {
        request.header("Cookie", &self.cookies).header("X-CSRF-Token", &self.csrf).header("X-Tenant-ID", tenant)
    }
}

#[tokio::test]
#[ignore = "requires a disposable BeeWork stack and Caddy mTLS access log"]
async fn live_monitor_stops_default_polling_after_revocation() {
    let portal = setting("WB01_TEST_PORTAL");
    let origin = channel::parse_origin(&setting("WB01_TEST_DEVICE")).unwrap();
    let email = setting("WB01_TEST_EMAIL");
    let password = setting("WB01_TEST_PASSWORD");
    let http = Client::builder().timeout(Duration::from_secs(5)).build().unwrap();
    let admin = PortalSession::login(&http, &portal, &email, &password).await;
    let platform = PortalSession::login(&http, &portal, &setting("WB01_TEST_PLATFORM_EMAIL"), &setting("WB01_TEST_PLATFORM_PASSWORD")).await;
    let tenant = admin.user["memberships"][0]["id"].as_str().unwrap();
    let licence = format!("{portal}/api/v1/platform/tenants/{tenant}/device-license");
    let current_licence = json_response(platform.authorize(http.get(&licence), tenant)).await;
    if current_licence["remaining"].as_u64().unwrap() == 0 {
        let limit = current_licence["device_limit"].as_u64().unwrap() + 1;
        let mut body = json!({ "device_limit": limit });
        if current_licence["row_version"] != 0 {
            body["row_version"] = current_licence["row_version"].clone();
        }
        json_response(platform.authorize(http.put(licence), tenant).json(&body)).await;
    }

    let profile = tempfile::tempdir().unwrap();
    let store = IdentityStore::open(profile.path()).unwrap();
    let csr = store.create_csr("WB01 live acceptance").unwrap();
    let issued = json_response(admin.authorize(http.post(format!("{portal}/api/v1/devices")), tenant).json(&json!({
        "name": format!("WB01 {}", uuid::Uuid::new_v4()),
        "user_id": admin.user["id"],
        "csr_pem": csr.csr_pem,
    }))).await;
    let get = |key: &str| issued[key].as_str().unwrap();
    let id = get("id");
    store.activate(get("certificate_pem"), get("ca_certificate_pem"), id, tenant, get("user_id")).unwrap();

    let mut roots = rustls::RootCertStore::empty();
    let pem = fs::read(setting("WB01_TEST_ROOT_PEM")).unwrap();
    let ca = rustls_pki_types::pem::PemObject::from_pem_slice(&pem).unwrap();
    roots.add(ca).unwrap();
    let client = Arc::new(DeviceClient::with_roots(origin, &store, roots).unwrap());
    let proof = client.login(&email, &password, None).await.unwrap();
    let Handshake::Allow { channel_token, .. } = client.handshake(&proof).await.unwrap() else { panic!("upgrade required") };
    let log_path = setting("WB01_TEST_PROXY_LOG");
    let log_start = fs::metadata(&log_path).unwrap().len() as usize;
    let work_dir = profile.path().canonicalize().unwrap().join("work");
    fs::create_dir(&work_dir).unwrap();
    let target = work_dir.join("sparse-file");
    // Large enough for revocation to land during a read; only metadata occupies disk space.
    fs::File::create(&target).unwrap().set_len(64 * 1024 * 1024 * 1024).unwrap();
    let document = json!({
        "allowed_directories": [work_dir], "allowed_actions": ["file.read"],
        "max_confirm_level": "L1", "offline_allowed": false,
    });
    for (session, path) in [
        (&platform, format!("{portal}/api/v1/platform/workbench/policy-ceilings/{tenant}")),
        (&admin, format!("{portal}/api/v1/workbench/policy")),
    ] {
        let current = session.authorize(http.get(&path), tenant).send().await.unwrap();
        let mut body = json!({"document": document});
        if current.status() != reqwest::StatusCode::NOT_FOUND {
            let current: Value = current.error_for_status().unwrap().json().await.unwrap();
            if current["row_version"] != 0 {
                body["row_version"] = current["row_version"].clone();
            }
        }
        json_response(session.authorize(http.put(&path), tenant).json(&body)).await;
    }

    let screen = Arc::new(Mutex::new(Screen::Connecting));
    let records = profile.path().join("executions");
    let executor = Arc::new(Executor::with_records_dir(records.clone()));
    let supervisor = tokio::spawn(supervise(client.clone(), proof, channel_token.clone(), screen.clone(), executor));
    tokio::time::timeout(Duration::from_secs(10), async {
        loop {
            if matches!(*screen.lock(), Screen::Ready { .. }) && fs::read_to_string(&log_path).unwrap()[log_start..].contains("/api/v1/device/tasks/pending") {
                break;
            }
            tokio::time::sleep(Duration::from_millis(25)).await;
        }
    }).await.unwrap();

    if let Ok(control) = env::var("WB01_TEST_OFFLINE_DIR") {
        let control = std::path::Path::new(&control);
        fs::write(control.join("ready"), id).unwrap();
        tokio::time::timeout(Duration::from_secs(15), async {
            while !matches!(*screen.lock(), Screen::Offline { .. }) {
                tokio::time::sleep(Duration::from_millis(25)).await;
            }
        }).await.unwrap();
        let offline_log_end = fs::metadata(&log_path).unwrap().len() as usize;
        let revoked = revoke(&admin, &http, &portal, tenant, id).await;
        fs::write(control.join("revoked"), revoked["revoked_at"].as_str().unwrap()).unwrap();
        tokio::time::timeout(Duration::from_secs(25), supervisor).await.unwrap().unwrap();
        assert!(matches!(*screen.lock(), Screen::Disabled));
        let log = fs::read_to_string(log_path).unwrap();
        let first: Value = serde_json::from_str(log[offline_log_end..].lines().next().unwrap()).unwrap();
        assert_eq!(first["request"]["uri"], "/api/v1/devices/handshake");
        assert_eq!(first["status"], 401);
        println!("WB01 offline device_id={id} revoked_at={} first_recovery_request=handshake status=401 screen=disabled", revoked["revoked_at"]);
        return;
    }

    let task = json_response(admin.authorize(http.post(format!("{portal}/api/v1/device-tasks")), tenant).json(&json!({
        "device_id": id, "action": {"kind": "file.read", "params": {"path": target}},
        "confirm_level": "L0", "idempotency_key": format!("wb01-{}", uuid::Uuid::new_v4()),
    }))).await;
    let task_id = task["id"].as_str().unwrap();
    let record = records.join(format!("{}-1.json", crate::keyring::short_digest(task_id)));
    tokio::time::timeout(Duration::from_secs(10), async {
        while !record.exists() {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    }).await.unwrap();
    let claimed: crate::executor::ExecutionRecord = serde_json::from_slice(&fs::read(&record).unwrap()).unwrap();
    assert_eq!(claimed.state, "claimed");
    let revoked = revoke(&admin, &http, &portal, tenant, id).await;
    let revoked_at = OffsetDateTime::parse(revoked["revoked_at"].as_str().unwrap(), &Rfc3339).unwrap();
    tokio::time::timeout(Duration::from_secs(30), supervisor).await.unwrap().unwrap();
    let disabled_at = OffsetDateTime::now_utc();
    assert!(matches!(*screen.lock(), Screen::Disabled));
    assert!(disabled_at >= revoked_at);
    let finished: crate::executor::ExecutionRecord = serde_json::from_slice(&fs::read(&record).unwrap()).unwrap();
    assert_eq!(finished.state, "done", "the worker must exit before the disabled screen");
    assert_eq!(finished.outcome.unwrap().outcome, "failed");
    let server_task = json_response(admin.authorize(http.get(format!("{portal}/api/v1/device-tasks/{task_id}")), tenant)).await;
    assert_eq!(server_task["status"], "needs_review");

    let audit = json_response(admin.authorize(http.get(format!("{portal}/api/v1/audit/events?limit=100")), tenant)).await;
    let closed = audit["events"].as_array().unwrap().iter().find(|event| {
        let details = &event["details"];
        details["device_id"] == id
            && details["cause"] == "device_revoked"
            && details["revoked_at"].as_str()
                .and_then(|value| OffsetDateTime::parse(value, &Rfc3339).ok()) == Some(revoked_at)
    }).expect("channel close and revoke share the same device and revocation instant");
    let closed_at = closed["details"]["closed_at"].as_str().unwrap();

    // Only the Rust screen transition is observed here. Leave the real window's paint receipt to native UI acceptance.
    let polls = || {
        fs::read_to_string(&log_path).unwrap()[log_start..].lines()
            .filter_map(|line| serde_json::from_str::<Value>(line).ok())
            .filter(|entry| entry["request"]["uri"].as_str().is_some_and(|path|
                path.starts_with("/api/v1/device/tasks/pending")
                    || matches!(path, "/api/v1/device/heartbeat" | "/api/v1/device/policy")))
            .collect::<Vec<_>>()
    };
    let before_wait = polls();
    assert!(before_wait.len() >= 3);
    tokio::time::sleep(channel::POLL_INTERVAL + Duration::from_millis(250)).await;
    assert_eq!(polls(), before_wait, "desktop sent another poll after disabling");
    let last_poll = before_wait.iter().map(|entry| entry["ts"].as_f64().unwrap() - entry["duration"].as_f64().unwrap())
        .fold(f64::NEG_INFINITY, f64::max);
    let delta = last_poll - revoked_at.unix_timestamp_nanos() as f64 / 1e9;
    let old_configuration_request = client.policy(&channel_token).await.unwrap_err();
    assert!(old_configuration_request.is_unauthorized());
    println!(
        "WB01 device_id={id} task_id={task_id} revoked_at={revoked_at} channel_closed_at={closed_at} Rust_disabled_at={disabled_at} polls={} last_poll_minus_revoke_seconds={delta:.3} Rust_disable_seconds={:.3} old_policy_status={}",
        before_wait.len(), (disabled_at - revoked_at).as_seconds_f64(), old_configuration_request.status()
    );
}


async fn revoke(admin: &PortalSession, http: &Client, portal: &str, tenant: &str, id: &str) -> Value {
    json_response(admin.authorize(http.post(format!("{portal}/api/v1/devices/{id}/revoke")), tenant)
        .json(&json!({ "reason": "WB01 live monitor acceptance" }))).await
}
