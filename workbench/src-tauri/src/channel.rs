//! Transport for the device domain. Only Rust can access the device key or channel token.
use std::{future::Future, sync::Arc, time::Duration};

use futures_util::StreamExt;
use serde::{Deserialize, Serialize};
use tokio_tungstenite::{Connector, tungstenite::{self, Message, client::IntoClientRequest}};
use url::Url;

use crate::{error::{WbError, WbResult}, identity::{Identity, IdentityStore}};

pub const POLL_INTERVAL: Duration = Duration::from_secs(5);
const REQUEST_TIMEOUT: Duration = Duration::from_secs(4);
const UNAUTHORIZED_CLOSE: u16 = 4401;

pub struct DeviceClient {
    http: reqwest::Client,
    origin: Url,
    tls: Arc<rustls::ClientConfig>,
    pub identity: Identity,
}

#[derive(Deserialize)]
#[serde(tag = "decision", rename_all = "snake_case")]
pub enum Handshake {
    Allow {
        device_id: String,
        tenant_id: String,
        user_id: String,
        channel_token: String,
    },
    UpgradeRequired {
        min_version: String,
        upgrade_url: Option<String>,
    },
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct PolicySnapshot {
    pub device_id: String,
    pub tenant_id: String,
    pub policy_version: u64,
    pub user_id: String,
    pub mgmt_tiers: Vec<String>,
    pub revoked: bool,
    pub policy: PolicyDocument,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub struct PolicyDocument {
    pub allowed_actions: Vec<String>,
    pub allowed_directories: Vec<String>,
    pub max_confirm_level: String,
    pub offline_allowed: bool,
}

#[derive(Debug, Deserialize)]
pub(crate) struct Dispatch {
    pub protocol_version: String,
    pub task_id: uuid::Uuid,
    pub attempt: u32,
    pub device_seq: u64,
    pub action: crate::policy::Action,
    pub confirm_level: String,
    pub action_digest: String,
    pub expires_at: String,
}

#[derive(Deserialize)]
pub(crate) struct Confirmation {
    pub confirmation_id: String,
    pub status: String,
}

#[derive(Debug, Deserialize, Serialize)]
pub struct DisabledReceipt {
    pub device_id: String,
    pub disabled_at: String,
}

pub fn parse_origin(value: &str) -> WbResult<Url> {
    let origin = Url::parse(value.trim()).map_err(|_| WbError::validation("设备服务地址无效"))?;
    if origin.scheme() != "https" || origin.host().is_none() || origin.path() != "/"
        || !origin.username().is_empty() || origin.password().is_some()
        || origin.query().is_some() || origin.fragment().is_some()
    {
        return Err(WbError::validation("请输入 HTTPS 设备域名，不含路径或账号信息"));
    }
    Ok(origin)
}

impl DeviceClient {
    pub fn new(origin: Url, store: &IdentityStore) -> WbResult<Self> {
        let (identity, cert, key) = store.tls_identity()?;
        let roots = rustls::RootCertStore::from_iter(webpki_roots::TLS_SERVER_ROOTS.iter().cloned());
        let tls = rustls::ClientConfig::builder()
            .with_root_certificates(roots).with_client_auth_cert(vec![cert], key)
            .map_err(|error| WbError::network("配置设备双向认证", error))?;
        let http = reqwest::Client::builder()
            .use_preconfigured_tls(tls.clone())
            .redirect(reqwest::redirect::Policy::none())
            .https_only(true)
            .timeout(REQUEST_TIMEOUT)
            .build()
            .map_err(|error| WbError::network("配置设备连接", error))?;
        Ok(Self { http, origin, tls: Arc::new(tls), identity })
    }

    pub fn origin(&self) -> &Url {
        &self.origin
    }

    fn url(&self, path: &str) -> Url {
        let mut url = self.origin.clone();
        url.set_path(path);
        url
    }

    pub async fn handshake(&self, login_proof: &str) -> WbResult<Handshake> {
        let response = checked(self.http.post(self.url("/api/v1/devices/handshake"))
            .bearer_auth(login_proof)
            .json(&serde_json::json!({ "client_version": env!("CARGO_PKG_VERSION") }))).await?;
        let handshake = decode(response).await?;
        if let Handshake::Allow { device_id, tenant_id, user_id, channel_token } = &handshake {
            if device_id != &self.identity.device_id || tenant_id != &self.identity.tenant_id
                || user_id != &self.identity.user_id || channel_token.is_empty()
            {
                return Err(WbError::validation("设备握手返回的身份与本机证书不符"));
            }
        }
        Ok(handshake)
    }

    pub async fn poll(&self, token: &str) -> WbResult<Option<PolicySnapshot>> {
        checked(self.http.post(self.url("/api/v1/device/heartbeat")).bearer_auth(token)).await?;
        self.policy(token).await
    }

    pub(crate) async fn policy(&self, token: &str) -> WbResult<Option<PolicySnapshot>> {
        let response = checked(self.http.get(self.url("/api/v1/device/policy")).bearer_auth(token)).await;
        let policy: PolicySnapshot = match response {
            Ok(response) => decode(response).await?,
            // BC-01-B is deployed independently. Heartbeat still detects an ended grant.
            Err(error) if error.status() == 404 => return Ok(None),
            Err(error) => return Err(error),
        };
        if policy.device_id != self.identity.device_id || policy.tenant_id != self.identity.tenant_id
            || policy.user_id != self.identity.user_id
        {
            return Err(WbError::validation("服务端返回的设备策略与本机身份不符"));
        }
        if policy.revoked {
            return Err(WbError::revoked("设备授权已失效"));
        }
        Ok(Some(policy))
    }

    pub(crate) async fn pending(&self, token: &str, cursor: u64) -> WbResult<Vec<Dispatch>> {
        #[derive(Deserialize)]
        struct Pending { items: Vec<Dispatch> }
        let response = checked(self.http.get(self.url("/api/v1/device/tasks/pending"))
            .bearer_auth(token).query(&[("after_seq", cursor)])).await?;
        Ok(decode::<Pending>(response).await?.items)
    }

    pub(crate) async fn confirmation(&self, token: &str, dispatch: &Dispatch) -> WbResult<Confirmation> {
        let response = checked(self.http.post(self.url(&format!("/api/v1/device/tasks/{}/confirmation", dispatch.task_id)))
            .bearer_auth(token)
            .json(&serde_json::json!({ "attempt": dispatch.attempt, "action": dispatch.action }))).await?;
        decode(response).await
    }

    pub(crate) async fn event(&self, token: &str, dispatch: &Dispatch, event: serde_json::Value) -> WbResult<()> {
        checked(self.http.post(self.url(&format!("/api/v1/device/tasks/{}/events", dispatch.task_id)))
            .bearer_auth(token).json(&event)).await?;
        Ok(())
    }

    pub async fn report_disabled(&self, receipt: &DisabledReceipt) -> WbResult<()> {
        checked(self.http.post(self.url("/api/v1/device/disabled")).json(receipt)).await?;
        Ok(())
    }

    /// Keep the existing device channel open so the server can signal and audit revocation.
    pub async fn wait_for_revocation(&self, token: &str) -> WbResult<()> {
        let mut url = self.url("/api/v1/device/channel");
        url.set_scheme("wss").map_err(|_| WbError::validation("任务通道地址无效"))?;
        let mut request = url.as_str().into_client_request().map_err(socket_error)?;
        let authorization = format!("Bearer {token}").parse()
            .map_err(|_| WbError::validation("设备令牌格式无效"))?;
        request.headers_mut().insert("Authorization", authorization);
        let (mut socket, _) = tokio::time::timeout(REQUEST_TIMEOUT, tokio_tungstenite::connect_async_tls_with_config(
            request, None, true, Some(Connector::Rustls(self.tls.clone())),
        )).await.map_err(|error| WbError::network("连接任务通道", error))?.map_err(socket_error)?;
        while let Some(message) = socket.next().await {
            if let Message::Close(Some(frame)) = message.map_err(socket_error)? {
                if u16::from(frame.code) == UNAUTHORIZED_CLOSE {
                    return Ok(());
                }
                break;
            }
        }
        Err(WbError::network("连接任务通道", "连接已关闭"))
    }
}

fn socket_error(error: tungstenite::Error) -> WbError {
    WbError::network("连接任务通道", error)
}

async fn checked(request: reqwest::RequestBuilder) -> WbResult<reqwest::Response> {
    let response = request.send().await.map_err(|error| WbError::network("请求设备服务", error.without_url()))?;
    checked_response(response).await
}

async fn checked_response(response: reqwest::Response) -> WbResult<reqwest::Response> {
    let status = response.status();
    if status.is_success() {
        return Ok(response);
    }
    #[derive(Deserialize)]
    struct Refusal { code: String, detail: String }
    let error = response.json::<Refusal>().await.ok();
    Err(match error {
        Some(error) => WbError::server(status.as_u16(), error.code, error.detail),
        None => WbError::server(status.as_u16(), "device.request_failed", "设备服务拒绝了请求"),
    })
}

async fn decode<T: serde::de::DeserializeOwned>(response: reqwest::Response) -> WbResult<T> {
    response.json().await.map_err(|error| WbError::network("读取设备服务响应", error.without_url()))
}

pub async fn poll_until_unauthorized<T, F, Fut>(mut request: F, mut show: impl FnMut(WbResult<T>))
where
    F: FnMut() -> Fut,
    Fut: Future<Output = WbResult<T>>,
{
    loop {
        let response = request().await;
        if response.as_ref().is_err_and(WbError::is_unauthorized) {
            return;
        }
        show(response);
        tokio::time::sleep(POLL_INTERVAL).await;
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Mutex;

    #[test]
    fn origin_rejects_plain_http_and_redirect_like_urls() {
        assert!(parse_origin("https://device.example.com:8443").is_ok());
        for invalid in ["http://device.example.com", "https://user@device.example.com",
                        "https://device.example.com/path", "https://device.example.com/?x", "file:///etc"] {
            assert!(parse_origin(invalid).is_err(), "{invalid}");
        }
    }

    #[tokio::test]
    async fn configuration_pull_recognizes_an_unauthorized_channel_token() {
        let response = tungstenite::http::Response::builder().status(401)
            .body(r#"{"code":"device.unauthorized","detail":"设备令牌缺失或已失效"}"#).unwrap();
        let error = checked_response(response.into()).await.unwrap_err();
        assert!(error.is_unauthorized());
        assert_eq!(error.code(), "device.unauthorized");
    }

    #[tokio::test(start_paused = true)]
    async fn default_poll_stops_after_unauthorized() {
        let start = tokio::time::Instant::now();
        let calls = Mutex::new(Vec::new());
        poll_until_unauthorized(|| async {
            let mut calls = calls.lock().unwrap();
            calls.push(start.elapsed());
            if calls.len() == 3 { Err(WbError::revoked("fixture revoked")) } else { Ok(()) }
        }, |_| {}).await;
        assert_eq!(*calls.lock().unwrap(), [Duration::ZERO, POLL_INTERVAL, POLL_INTERVAL * 2]);
        println!("default polling: requests at {:?}; stopped on 401 at {:?}", *calls.lock().unwrap(), start.elapsed());
        tokio::time::advance(POLL_INTERVAL * 10).await;
        assert_eq!(calls.lock().unwrap().len(), 3);
    }
}
