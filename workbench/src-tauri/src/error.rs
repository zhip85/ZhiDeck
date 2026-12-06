//! Errors of the Workbench core. Every error carries a stable machine-readable code and a sentence for the person.

use serde::Serialize;

#[derive(Debug, thiserror::Error)]
pub enum WbError {
    #[error("{}", message)]
    Validation { code: &'static str, message: String },
    #[error("{}", message)]
    Storage { code: &'static str, message: String },
    #[error("{}", message)]
    Policy { code: &'static str, message: String },
    #[error("{}", message)]
    Server { code: String, status: u16, message: String },
    #[error("{}", message)]
    Network { code: &'static str, message: String },
}

impl WbError {
    pub fn validation(message: impl Into<String>) -> Self {
        Self::Validation { code: "wb.validation", message: message.into() }
    }

    pub fn storage(what: &str, error: impl std::fmt::Display) -> Self {
        Self::Storage { code: "wb.storage", message: format!("{what}失败：{error}") }
    }

    /// The policy engine refused an action (PLAN 3.3, confirmation level L3 is always refused).
    pub fn policy(message: impl Into<String>) -> Self {
        Self::Policy { code: "wb.policy_denied", message: message.into() }
    }

    pub fn server(status: u16, code: impl Into<String>, message: impl Into<String>) -> Self {
        Self::Server { code: code.into(), status, message: message.into() }
    }

    pub fn network(what: &str, error: impl std::fmt::Display) -> Self {
        Self::Network { code: "wb.network", message: format!("{what}失败：{error}") }
    }

    /// The device was refused by the server: revoked, or the signed-in user may not use it (AC-WB01-2).
    pub fn revoked(message: impl Into<String>) -> Self {
        Self::Server { code: "device.revoked".into(), status: 401, message: message.into() }
    }

    pub fn code(&self) -> &str {
        match self {
            Self::Validation { code, .. } | Self::Storage { code, .. } | Self::Policy { code, .. } | Self::Network { code, .. } => code,
            Self::Server { code, .. } => code,
        }
    }

    pub fn status(&self) -> u16 {
        match self {
            Self::Server { status, .. } => *status,
            _ => 0,
        }
    }

    pub fn message(&self) -> &str {
        match self {
            Self::Validation { message, .. }
            | Self::Storage { message, .. }
            | Self::Policy { message, .. }
            | Self::Server { message, .. }
            | Self::Network { message, .. } => message,
        }
    }

    /// Whether the server has ended this device's grant: the client must go to the disabled page and stop (AC-WB01-3).
    pub fn is_unauthorized(&self) -> bool {
        matches!(self, Self::Server { status: 401, .. })
    }
}

impl From<serde_json::Error> for WbError {
    fn from(error: serde_json::Error) -> Self {
        Self::storage("解析数据", error)
    }
}

/// Shape every Tauri command returns, so the UI gets the code and the sentence, not a bare string.
#[derive(Debug, Clone, Serialize)]
pub struct WbFailure {
    pub code: String,
    pub status: u16,
    pub message: String,
}

impl From<&WbError> for WbFailure {
    fn from(error: &WbError) -> Self {
        Self { code: error.code().to_string(), status: error.status(), message: error.message().to_string() }
    }
}

pub type WbResult<T> = Result<T, WbError>;
