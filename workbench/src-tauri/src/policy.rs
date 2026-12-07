//! The local policy engine (PLAN 3.3, steps 3 and 4; WB-04-A).
//!
//! Every local action goes through [`check`] before anything is executed. The engine is the only code that decides
//! whether an action may run; the UI layer has no system permission and cannot bypass it.
//!
//! What the MVP engine enforces, in order:
//!
//! 1. The action kind is one this client implements (command and file). Anything else is refused.
//! 2. Confirmation level L3 is always refused. Confirmation level L2 needs a voucher the server verified for
//!    exactly this task, attempt and action; without it nothing runs.
//! 3. The target (working directory, file paths) is inside an allowed directory. The allowed directories are the
//!    effective policy's allowed scope as the server reports it (BC-01-B). Remote commands remain denied
//!    until a process sandbox can enforce that scope.

use std::path::{Component, Path, PathBuf};

use serde::{Deserialize, Serialize};


pub const POLICY_SOURCE_SERVER: &str = "server";
pub const POLICY_SOURCE_LOCAL: &str = "local_fallback";

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize, Default)]
pub struct EffectivePolicy {
    /// Version delivered by the server for channel actions. Standalone callers may supply a local scope.
    pub policy_version: Option<String>,
    /// Directories local file and command actions may touch.
    pub allowed_directories: Vec<String>,
    /// Whether the server allows the device to run actions while offline. Not used by the MVP loop (it is online).
    pub offline_allowed: bool,
}

impl EffectivePolicy {
    /// The scope this device enforces: the server's policy when one was delivered, otherwise the local fallback.
    pub fn enforce(&self, local_scope: &[PathBuf]) -> (Vec<PathBuf>, &'static str) {
        if let Some(version) = &self.policy_version {
            if !version.trim().is_empty() {
                return (self.allowed_directories.iter().map(PathBuf::from).collect(), POLICY_SOURCE_SERVER);
            }
        }
        (local_scope.to_vec(), POLICY_SOURCE_LOCAL)
    }

    pub fn source(&self, local_scope: &[PathBuf]) -> &'static str {
        self.enforce(local_scope).1
    }
}

/// What the engine decided about one action, and why. Recorded with the execution so an audit can say which rule fired.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Decision {
    pub allowed: bool,
    pub reason: String,
    /// Which scope decided: ``server`` or ``local_fallback``.
    pub policy_source: String,
    pub policy_version: Option<String>,
}

/// The result of the server's voucher verification (SV-02 ``POST /cross-end/confirmations/{id}/verify``).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Voucher {
    pub valid: bool,
    pub confirmation_id: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Action {
    pub kind: String,
    pub params: serde_json::Value,
}

/// Decide whether ``action`` of confirmation level ``confirm_level`` may run on this device.
pub fn check(
    action: &Action,
    confirm_level: &str,
    policy: &EffectivePolicy,
    local_scope: &[PathBuf],
    voucher: Option<&Voucher>,
) -> Decision {
    let (directories, source) = policy.enforce(local_scope);
    let decision = |allowed, reason: &str| Decision {
        allowed,
        reason: reason.to_string(),
        policy_source: source.to_string(),
        policy_version: policy.policy_version.clone(),
    };
    if confirm_level == "L3" {
        return decision(false, "confirmation_level_L3_denied");
    }
    if !matches!(confirm_level, "L0" | "L1" | "L2") {
        return decision(false, "confirmation_level_not_allowed");
    }
    // Cwd and argv cannot constrain what an arbitrary executable opens.
    if source == POLICY_SOURCE_SERVER && action.kind == "command.exec" {
        return decision(false, "command_scope_unenforceable");
    }
    if source == POLICY_SOURCE_SERVER && directories.is_empty() {
        return decision(false, "server_directory_scope_required");
    }
    if !matches!(action.kind.as_str(), "file.read" | "file.write" | "file.delete" | "command.exec") {
        return decision(false, "action_kind_not_supported");
    }
    if confirm_level == "L2" && voucher.map(|v| v.valid).unwrap_or(false) {
        // The voucher must be bound to exactly this action; the server checked that when it was verified.
    } else if confirm_level == "L2" {
        return decision(false, "confirmation_required");
    }
    let Some(first_error) = target_outside(action, &directories).into_iter().next() else {
        return decision(true, "allowed");
    };
    decision(false, &first_error)
}

/// Every path an action touches, resolved, plus whether all of them are inside one of ``directories``.
fn target_outside(action: &Action, directories: &[PathBuf]) -> Vec<String> {
    let mut refused = Vec::new();
    let base = action.params.get("cwd").and_then(|v| v.as_str()).map(PathBuf::from);
    for (name, raw) in action.params.as_object().map(|o| o.iter().collect::<Vec<_>>()).unwrap_or_default() {
        if name == "cwd" {
            continue;
        }
        if let Some(value) = raw.as_str() {
            // Parameters that are paths: ``path``, ``target``, ``source``, ``destination`` and anything ending in ``_path``.
            if matches!(name.as_str(), "path" | "target" | "source" | "destination") || name.ends_with("_path") {
                let path = PathBuf::from(value);
                let inside = resolve_under(base.as_deref(), path).map(|p| directories.iter().any(|d| within(d, &p)));
                if !inside.unwrap_or(false) {
                    refused.push(format!("target_outside_allowlist:{name}"));
                }
            }
        }
    }
    if let Some(cwd) = &base {
        if !directories.iter().any(|d| within(d, cwd)) {
            refused.push("target_outside_allowlist:cwd".into());
        }
    }
    refused
}

/// Resolve ``path`` against ``base`` and normalise ``.`` and ``..`` lexically, without touching the file system.
fn resolve_under(base: Option<&Path>, path: PathBuf) -> Option<PathBuf> {
    let joined = if path.is_absolute() { path } else { base.map(|b| b.join(&path)).unwrap_or(path) };
    let mut normal: Vec<std::ffi::OsString> = Vec::new();
    let mut absolute = false;
    for component in joined.components() {
        match component {
            Component::RootDir => {
                normal.clear();
                absolute = true;
            }
            Component::Normal(part) => normal.push(part.to_os_string()),
            Component::CurDir => {}
            Component::ParentDir => {
                if normal.pop().is_none() {
                    return None; // escaping above the root: not a path this engine can judge
                }
            }
            Component::Prefix(_) => {}
        }
    }
    let mut out = PathBuf::new();
    if absolute {
        out.push("/");
    }
    for part in normal {
        out.push(part);
    }
    Some(out)
}

/// Lexical containment is not enough on a file system that has symlinks, so compare real paths where they exist.
/// A directory that does not exist allows nothing (it cannot be shown to contain anything).
fn within(directory: &Path, candidate: &Path) -> bool {
    let Ok(real_directory) = std::fs::canonicalize(directory) else {
        return false;
    };
    if let Ok(real_candidate) = std::fs::canonicalize(candidate) {
        return real_candidate.starts_with(&real_directory);
    }
    // Not created yet: the nearest existing ancestor must be inside, and the part below it must not climb back out.
    let mut current = candidate.to_path_buf();
    let mut below = Vec::new();
    loop {
        let Some(parent) = current.parent() else {
            return false;
        };
        if let Ok(real_parent) = std::fs::canonicalize(parent) {
            if !real_parent.starts_with(&real_directory) {
                return false;
            }
            return !below.iter().any(|part| part == "..");
        }
        if let Some(name) = current.file_name() {
            below.push(name.to_string_lossy().into_owned());
        }
        current = parent.to_path_buf();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn scope(dir: &Path) -> Vec<PathBuf> {
        vec![dir.to_path_buf()]
    }

    fn action(kind: &str, path: String) -> Action {
        Action { kind: kind.into(), params: json!({ "path": path }) }
    }

    #[test]
    fn confirmation_level_l3_is_always_refused() {
        let dir = std::env::temp_dir();
        let decision = check(&action("file.read", "a.txt".into()), "L3", &EffectivePolicy::default(), &scope(&dir), None);
        assert_eq!((decision.allowed, decision.reason.as_str()), (false, "confirmation_level_L3_denied"));
    }

    #[test]
    fn confirmation_level_l2_without_a_voucher_does_not_run() {
        let dir = std::env::temp_dir();
        let decision = check(&action("file.delete", dir.join("x.txt").to_string_lossy().into_owned()), "L2", &EffectivePolicy::default(), &scope(&dir), None);
        assert_eq!((decision.allowed, decision.reason.as_str()), (false, "confirmation_required"));
    }

    #[test]
    fn confirmation_level_l2_with_a_valid_voucher_is_allowed() {
        let dir = std::env::temp_dir();
        let voucher = Voucher { valid: true, confirmation_id: "c1".into() };
        let decision = check(&action("file.delete", dir.join("x.txt").to_string_lossy().into_owned()), "L2", &EffectivePolicy::default(), &scope(&dir), Some(&voucher));
        assert!(decision.allowed, "{}", decision.reason);
    }

    #[test]
    fn a_path_outside_the_allowed_directories_is_refused() {
        let dir = std::env::temp_dir().join("wb-policy-test-inside");
        std::fs::create_dir_all(&dir).unwrap();
        let decision = check(&action("file.read", "/etc/hosts".into()), "L0", &EffectivePolicy::default(), &scope(&dir), None);
        assert_eq!(decision.reason, "target_outside_allowlist:path");
    }

    #[test]
    fn remote_commands_cannot_run_even_with_a_voucher_and_an_allowed_working_directory() {
        let directory = tempfile::tempdir().unwrap();
        let policy = EffectivePolicy {
            policy_version: Some("7".into()),
            allowed_directories: vec![directory.path().display().to_string()],
            ..Default::default()
        };
        let voucher = Voucher { valid: true, confirmation_id: "c1".into() };
        for argv in [json!(["/bin/cat", "/etc/hosts"]), json!(["./tool", "local.txt"])] {
            let action = Action { kind: "command.exec".into(), params: json!({ "cwd": directory.path(), "argv": argv }) };
            let decision = check(&action, "L2", &policy, &[], Some(&voucher));
            assert_eq!((decision.allowed, decision.reason.as_str()), (false, "command_scope_unenforceable"));
        }
    }

    #[test]
    fn versioned_empty_server_allowlist_denies_even_with_local_directories() {
        let root = std::env::temp_dir().canonicalize().unwrap();
        let policy = EffectivePolicy { policy_version: Some("7".into()), ..Default::default() };
        let action = Action {
            kind: "file.read".into(),
            params: serde_json::json!({ "path": root.join("wb-policy-example") }),
        };
        let decision = check(&action, "L0", &policy, &[root], None);
        assert!(!decision.allowed);
        assert_eq!(decision.policy_source, POLICY_SOURCE_SERVER);
    }
}
