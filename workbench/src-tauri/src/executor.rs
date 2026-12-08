//! Local execution of task actions (PLAN WB-04-A, MVP: file and command).
//!
//! Ordering follows PLAN 3.2 so that a crash can never cause a second execution of something that may already
//! have taken effect:
//!
//! 1. claim the (task, attempt) exclusively in a durable execution record — *before* acting;
//! 2. act;
//! 3. write the outcome to the same record — *before* it is reported to the server;
//! 4. the report is sent by the caller; if that fails, the record still holds the outcome and only it is re-sent.
//!
//! A task whose record says "claimed" but has no outcome is **not** re-run: whether the action took effect cannot
//! be known, so it is reported as ``needs_review`` instead.
//!
//! Commands run without a shell (argv passed straight to the OS), so no quoting, expansion or injection applies.

use std::fs;
use std::io::{Read, Seek, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::{Arc, atomic::{AtomicBool, Ordering}};
use std::time::{Duration, Instant};

use serde::{Deserialize, Serialize};

use crate::error::{WbError, WbResult};
use crate::policy::{self, Action, EffectivePolicy, Voucher};
use crate::keyring::short_digest;

/// Output kept per stream; the rest is discarded so a chatty command cannot flood the server (8 KB event limit).
const OUTPUT_LIMIT: usize = 3000;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ExecutionRecord {
    pub task_id: String,
    pub attempt: u32,
    pub action_digest: String,
    /// ``claimed`` then ``done``. A record that is still ``claimed`` was interrupted after it may have acted.
    pub state: String,
    #[serde(default)]
    pub outcome: Option<ExecutionOutcome>,
    pub claimed_at: u64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ExecutionOutcome {
    /// ``success`` | ``failed`` | ``needs_review`` | ``rejected``
    pub outcome: String,
    pub payload: serde_json::Value,
    pub reason: Option<String>,
    pub finished_at: u64,
}

/// What the executor did, for the caller to report to the server.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Executed {
    pub outcome: String,
    pub payload: serde_json::Value,
    pub reason: Option<String>,
    /// ``true`` when the action actually ran in this call; ``false`` when it was refused, or an earlier result was reused.
    pub ran: bool,
    pub policy: policy::Decision,
}

#[derive(Clone, Default)]
pub struct Cancellation(Arc<CancellationState>);

#[derive(Default)]
struct CancellationState {
    cancelled: AtomicBool,
    wake_worker: tokio::sync::Notify,
}

impl Cancellation {
    pub fn cancel(&self) {
        self.0.cancelled.store(true, Ordering::Release);
        self.0.wake_worker.notify_one();
    }

    pub fn cancelled(&self) -> bool {
        self.0.cancelled.load(Ordering::Acquire)
    }

    pub(crate) async fn wait(&self) {
        if !self.cancelled() {
            self.0.wake_worker.notified().await;
        }
    }
}

pub struct Executor {
    /// Where execution records are kept; fixed when the executor is created, so tests can use a private directory.
    records_dir: PathBuf,
}

impl Default for Executor {
    fn default() -> Self {
        Self { records_dir: crate::keyring::data_dir().join("executions") }
    }
}

impl Executor {
    pub fn new() -> Self {
        Self::default()
    }

    /// An executor whose execution records live in ``records_dir``.
    pub fn with_records_dir(records_dir: PathBuf) -> Self {
        Self { records_dir }
    }

    fn record_path(&self, task_id: &str, attempt: u32) -> PathBuf {
        self.records_dir.join(format!("{}-{}.json", short_digest(task_id), attempt))
    }

    fn load(path: &Path) -> WbResult<Option<ExecutionRecord>> {
        match fs::read(path) {
            Ok(bytes) => Ok(Some(serde_json::from_slice(&bytes)?)),
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(None),
            Err(error) => Err(WbError::storage("读取执行记录", error)),
        }
    }

    fn store(&self, path: &Path, record: &ExecutionRecord, claim: bool) -> WbResult<bool> {
        fs::create_dir_all(&self.records_dir).map_err(|e| WbError::storage("创建执行记录目录", e))?;
        let mut file = tempfile::NamedTempFile::new_in(&self.records_dir).map_err(|e| WbError::storage("写入执行记录", e))?;
        serde_json::to_writer(file.as_file_mut(), record)?;
        file.as_file().sync_all().map_err(|e| WbError::storage("写入执行记录", e))?;
        let result = if claim { file.persist_noclobber(path) } else { file.persist(path) };
        match result {
            Ok(_) => Ok(true),
            Err(error) if claim && error.error.kind() == std::io::ErrorKind::AlreadyExists => Ok(false),
            Err(error) => Err(WbError::storage("保存执行记录", error)),
        }
    }

    pub(crate) fn recover(&self, task_id: &str, attempt: u32, digest: &str) -> WbResult<Option<ExecutionOutcome>> {
        let path = self.record_path(task_id, attempt);
        let record = match Self::load(&path) {
            Ok(None) => return Ok(None),
            Ok(Some(record)) if record.action_digest == digest => record,
            _ => return Ok(Some(ExecutionOutcome {
                outcome: "needs_review".into(),
                payload: serde_json::json!({"evidence": "execution_record_invalid"}),
                reason: Some("执行记录损坏或动作摘要不一致".into()),
                finished_at: 0,
            })),
        };
        Ok(Some(record.outcome.unwrap_or_else(|| ExecutionOutcome {
            outcome: "needs_review".into(),
            payload: serde_json::json!({"evidence": "execution_record_claimed_without_outcome", "claimed_at": record.claimed_at}),
            reason: Some("上次执行被中断，无法确定动作是否已生效，未重复执行".into()),
            finished_at: 0,
        })))
    }

    /// Run one action, or answer from the record if this (task, attempt) was seen before.
    pub fn execute(
        &self,
        task_id: &str,
        attempt: u32,
        action: &Action,
        confirm_level: &str,
        action_digest: &str,
        policy_scope: &EffectivePolicy,
        local_scope: &[PathBuf],
        voucher: Option<&Voucher>,
        now: u64,
    ) -> WbResult<Executed> {
        self.execute_cancellable(task_id, attempt, action, confirm_level, action_digest, policy_scope, local_scope, voucher, now, &Cancellation::default())
    }

    pub fn execute_cancellable(
        &self,
        task_id: &str,
        attempt: u32,
        action: &Action,
        confirm_level: &str,
        action_digest: &str,
        policy_scope: &EffectivePolicy,
        local_scope: &[PathBuf],
        voucher: Option<&Voucher>,
        now: u64,
        cancellation: &Cancellation,
    ) -> WbResult<Executed> {
        if cancellation.cancelled() {
            return Err(WbError::policy("设备授权已失效，动作未启动"));
        }
        let path = self.record_path(task_id, attempt);
        if let Some(existing) = self.recover(task_id, attempt, action_digest)? {
            return Ok(recovered(existing));
        }

        let decision = policy::check(action, confirm_level, policy_scope, local_scope, voucher);
        if !decision.allowed {
            return Ok(Executed {
                outcome: "rejected".to_string(),
                payload: serde_json::json!({ "reason": decision.reason, "policy_source": decision.policy_source, "policy_version": decision.policy_version }),
                reason: Some(decision.reason.clone()),
                ran: false,
                policy: decision,
            });
        }

        // 1. Claim durably before anything has an effect.
        let record = ExecutionRecord {
            task_id: task_id.to_string(),
            attempt,
            action_digest: action_digest.to_string(),
            state: "claimed".into(),
            outcome: None,
            claimed_at: now,
        };
        if !self.store(&path, &record, true)? {
            let existing = self.recover(task_id, attempt, action_digest)?
                .ok_or_else(|| WbError::storage("认领任务", "任务已由另一个进程认领"))?;
            return Ok(recovered(existing));
        }

        // 2. Act.
        let started = Instant::now();
        let (outcome, payload, reason) = run(action, cancellation);
        let outcome = if outcome == "rejected" { "failed".to_string() } else { outcome };
        let elapsed = started.elapsed().as_millis();

        // 3. Record the outcome before anyone reports it.
        let outcome_record = ExecutionOutcome {
            outcome: outcome.clone(),
            payload: payload.clone(),
            reason: reason.clone(),
            finished_at: now + u64::try_from(elapsed / 1000).unwrap_or(0),
        };
        let mut finished = record;
        finished.state = "done".into();
        finished.outcome = Some(outcome_record.clone());
        self.store(&path, &finished, false)?;

        Ok(Executed { outcome, payload, reason, ran: true, policy: decision })
    }

}

fn recovered(outcome: ExecutionOutcome) -> Executed {
    Executed {
        policy: policy::Decision {
            allowed: outcome.outcome == "success",
            reason: if outcome.outcome == "needs_review" { "interrupted_not_rerun" } else { "reused_recorded_outcome" }.into(),
            policy_source: String::new(),
            policy_version: None,
        },
        outcome: outcome.outcome,
        payload: outcome.payload,
        reason: outcome.reason,
        ran: false,
    }
}

fn clip(bytes: &[u8], total: u64) -> String {
    let text = String::from_utf8_lossy(bytes);
    if text.len() <= OUTPUT_LIMIT && total <= bytes.len() as u64 {
        return text.into_owned();
    }
    let mut cut = OUTPUT_LIMIT.min(text.len());
    while !text.is_char_boundary(cut) {
        cut -= 1;
    }
    format!("{}…（已截断，共 {total} 字节）", &text[..cut])
}

/// The action itself. Each arm returns ``(outcome, payload, reason)``.
fn run(action: &Action, cancellation: &Cancellation) -> (String, serde_json::Value, Option<String>) {
    if cancellation.cancelled() {
        return ("rejected".into(), serde_json::json!({}), Some("设备授权已失效，动作未启动".into()));
    }
    let params = &action.params;
    let text = |name: &str| params.get(name).and_then(|v| v.as_str());
    let cwd = text("cwd").map(PathBuf::from);
    match action.kind.as_str() {
        "file.read" => match text("path") {
            Some(path) => match read_file(&resolve(&cwd, path), cancellation) {
                Ok((preview, total)) => ("success".into(), serde_json::json!({ "path": path, "content": preview, "bytes": total }), None),
                Err(error) => ("failed".into(), serde_json::json!({ "path": path }), Some(format!("读取文件失败：{error}"))),
            },
            None => ("failed".into(), serde_json::json!({}), Some("缺少 path".into())),
        },
        "file.write" => {
            let (Some(path), Some(content)) = (text("path"), params.get("content")) else {
                return ("failed".into(), serde_json::json!({}), Some("缺少 path 或 content".into()));
            };
            let content = content.as_str().map(str::to_string).unwrap_or_else(|| content.to_string());
            match write_file(&resolve(&cwd, path), content.as_bytes(), cancellation) {
                Ok(()) => ("success".into(), serde_json::json!({ "path": path, "bytes": content.len() }), None),
                Err(error) => ("failed".into(), serde_json::json!({ "path": path }), Some(format!("写入文件失败：{error}"))),
            }
        }
        "file.delete" => match text("path").map(|p| resolve(&cwd, p)) {
            Some(path) => match fs::remove_file(&path).or_else(|error| if error.kind() == std::io::ErrorKind::NotFound { Ok(()) } else { Err(error) }) {
                Ok(()) => ("success".into(), serde_json::json!({ "path": path.to_string_lossy() }), None),
                Err(error) => ("failed".into(), serde_json::json!({ "path": path.to_string_lossy() }), Some(format!("删除文件失败：{error}"))),
            },
            None => ("failed".into(), serde_json::json!({}), Some("缺少 path".into())),
        },
        "command.exec" => {
            let Some(argv) = params.get("argv").and_then(|v| v.as_array()) else {
                return ("failed".into(), serde_json::json!({}), Some("缺少 argv".into()));
            };
            let argv: Vec<String> = argv.iter().map(|v| v.as_str().unwrap_or_default().to_string()).collect();
            if argv.is_empty() || argv[0].is_empty() {
                return ("failed".into(), serde_json::json!({}), Some("argv 不能为空".into()));
            }
            // No ``cwd`` means the command inherits this process's working directory; an empty path would not start.
            let mut command = Command::new(&argv[0]);
            command.args(&argv[1..]).stdin(Stdio::null());
            if let Some(directory) = &cwd {
                command.current_dir(directory);
            }
            match run_command(command, cancellation) {
                Ok(Some((status, stdout, stderr))) => {
                    let success = status.success();
                    let payload = serde_json::json!({
                        "argv": argv, "exit_code": status.code(), "stdout": stdout, "stderr": stderr,
                    });
                    let reason = (!success).then(|| format!("命令以状态 {status} 结束"));
                    (if success { "success" } else { "failed" }.into(), payload, reason)
                }
                Ok(None) => ("needs_review".into(), serde_json::json!({ "reason": "authorization_ended" }), Some("设备授权已失效，命令已中止".into())),
                Err(error) => ("failed".into(), serde_json::json!({ "argv": argv }), Some(format!("无法运行命令：{error}"))),
            }
        }
        other => ("rejected".into(), serde_json::json!({ "kind": other }), Some("不支持的动作类型".into())),
    }
}

fn run_command(
    mut command: Command,
    cancellation: &Cancellation,
) -> std::io::Result<Option<(std::process::ExitStatus, String, String)>> {
    let mut stdout = tempfile::tempfile()?;
    let mut stderr = tempfile::tempfile()?;
    command.stdout(Stdio::from(stdout.try_clone()?)).stderr(Stdio::from(stderr.try_clone()?));
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        command.process_group(0);
    }
    if cancellation.cancelled() {
        return Ok(None);
    }
    let mut child = command.spawn()?;
    let status = loop {
        if cancellation.cancelled() {
            #[cfg(unix)]
            // This child was started in its own process group. Signal it before reaping the leader.
            unsafe { libc::kill(-(child.id() as libc::pid_t), libc::SIGKILL); }
            #[cfg(not(unix))]
            child.kill()?;
            child.wait()?;
            return Ok(None);
        }
        if let Some(status) = child.try_wait()? {
            break status;
        }
        std::thread::sleep(Duration::from_millis(20));
    };
    fn output(file: &mut fs::File) -> std::io::Result<String> {
        file.rewind()?;
        let mut bytes = Vec::new();
        file.take((OUTPUT_LIMIT + 4) as u64).read_to_end(&mut bytes)?;
        Ok(clip(&bytes, file.metadata()?.len()))
    }
    Ok(Some((status, output(&mut stdout)?, output(&mut stderr)?)))
}

fn resolve(cwd: &Option<PathBuf>, path: &str) -> PathBuf {
    let path = PathBuf::from(path);
    match cwd {
        Some(base) if path.is_relative() => base.join(path),
        _ => path,
    }
}

fn check_cancellation(cancellation: &Cancellation) -> std::io::Result<()> {
    if cancellation.cancelled() {
        return Err(std::io::Error::other("设备授权已失效，文件操作已中止"));
    }
    Ok(())
}

fn read_file(path: &Path, cancellation: &Cancellation) -> std::io::Result<(String, u64)> {
    check_cancellation(cancellation)?;
    let mut options = fs::OpenOptions::new();
    options.read(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        // Reject pipes and devices without waiting for a peer to open them.
        options.custom_flags(libc::O_NONBLOCK);
    }
    let mut file = options.open(path)?;
    if !file.metadata()?.is_file() {
        return Err(std::io::Error::other("只支持读取普通文件"));
    }
    let mut preview = Vec::with_capacity(OUTPUT_LIMIT + 4);
    let mut total = 0;
    let mut chunk = [0u8; 16 * 1024];
    loop {
        check_cancellation(cancellation)?;
        let read = file.read(&mut chunk)?;
        if read == 0 {
            break;
        }
        total += read as u64;
        let remaining = OUTPUT_LIMIT + 4 - preview.len();
        preview.extend_from_slice(&chunk[..read.min(remaining)]);
    }
    Ok((clip(&preview, total), total))
}

fn write_file(path: &Path, bytes: &[u8], cancellation: &Cancellation) -> std::io::Result<()> {
    check_cancellation(cancellation)?;
    if let Some(parent) = path.parent().filter(|p| !p.as_os_str().is_empty()) {
        fs::create_dir_all(parent)?;
    }
    let mut options = fs::OpenOptions::new();
    options.write(true).create(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o644).custom_flags(libc::O_NONBLOCK);
    }
    let mut file = options.open(path)?;
    if !file.metadata()?.is_file() {
        return Err(std::io::Error::other("只支持写入普通文件"));
    }
    check_cancellation(cancellation)?;
    file.set_len(0)?;
    file.write_all(bytes)?;
    file.sync_all()
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    struct Sandbox {
        dir: PathBuf,
        _marker: (),
    }

    impl Sandbox {
        /// A private data directory per test: execution records never touch a real profile.
        fn new(tag: &str) -> Self {
            let dir = std::env::temp_dir().join(format!("wb-executor-test-{tag}-{}", std::process::id()));
            let _ = std::fs::remove_dir_all(&dir);
            std::fs::create_dir_all(dir.join("work")).unwrap();
            std::fs::create_dir_all(dir.join("data")).unwrap();
            Self { dir, _marker: () }
        }
    }

    impl Drop for Sandbox {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.dir);
        }
    }

    fn file_action(kind: &str, dir: &Path, name: &str, content: Option<&str>) -> Action {
        let mut params = json!({ "path": name });
        if let Some(content) = content {
            params["content"] = json!(content);
        }
        let _ = dir;
        Action { kind: kind.into(), params }
    }

    fn run(executor: &Executor, dir: &Path, task: &str, action: &Action, level: &str) -> Executed {
        let scope = vec![dir.join("work")];
        executor.execute(task, 1, action, level, "digest", &EffectivePolicy::default(), &scope, None, 1_000).unwrap()
    }

    fn guarded(tag: &str, body: impl FnOnce(&Path)) {
        let sandbox = Sandbox::new(tag);
        body(&sandbox.dir);
    }

    #[test]
    fn a_file_is_written_then_read_back_inside_the_allowlist() {
        guarded("write-read", |dir| {
            let executor = Executor::with_records_dir(dir.join("records"));
            let path = dir.join("work").join("note.txt");
            let written = run(&executor, dir, "task-write", &file_action("file.write", dir, &path.to_string_lossy(), Some("你好，Workbench")), "L0");
            assert_eq!(written.outcome, "success");
            assert!(written.ran);
            let read = run(&executor, dir, "task-read", &file_action("file.read", dir, &path.to_string_lossy(), None), "L0");
            assert_eq!((read.outcome.as_str(), read.payload["content"].as_str().unwrap()), ("success", "你好，Workbench"));
        });
    }

    #[test]
    fn a_path_outside_the_allowlist_is_refused_and_nothing_is_written() {
        guarded("outside", |dir| {
            let executor = Executor::with_records_dir(dir.join("records"));
            let outside = dir.join("outside.txt");
            let result = run(&executor, dir, "task-outside", &file_action("file.write", dir, &outside.to_string_lossy(), Some("x")), "L0");
            assert_eq!((result.outcome.as_str(), result.ran), ("rejected", false));
            assert!(!outside.exists(), "a refused action must leave nothing behind");
        });
    }

    #[test]
    fn a_file_is_deleted_with_a_voucher_and_not_without_one() {
        guarded("delete", |dir| {
            let executor = Executor::with_records_dir(dir.join("records"));
            let path = dir.join("work").join("gone.txt");
            std::fs::write(&path, " bye ").unwrap();
            let action = file_action("file.delete", dir, &path.to_string_lossy(), None);
            let scope = vec![dir.join("work")];
            let without = executor.execute("task-delete", 1, &action, "L2", "d", &EffectivePolicy::default(), &scope, None, 1).unwrap();
            assert_eq!((without.outcome.as_str(), without.ran), ("rejected", false));
            assert!(path.exists());
            let voucher = Voucher { valid: true, confirmation_id: "c".into() };
            let with = executor.execute("task-delete", 1, &action, "L2", "d", &EffectivePolicy::default(), &scope, Some(&voucher), 1).unwrap();
            assert_eq!((with.outcome.as_str(), with.ran), ("success", true));
            assert!(!path.exists());
        });
    }

    #[test]
    fn the_same_task_and_attempt_never_runs_twice() {
        guarded("twice", |dir| {
            let executor = Executor::with_records_dir(dir.join("records"));
            let path = dir.join("work").join("once.txt");
            let action = file_action("file.write", dir, &path.to_string_lossy(), Some("first"));
            let scope = vec![dir.join("work")];
            let first = executor.execute("task-once", 1, &action, "L0", "d", &EffectivePolicy::default(), &scope, None, 1).unwrap();
            let second = executor.execute("task-once", 1, &action, "L0", "d", &EffectivePolicy::default(), &scope, None, 2).unwrap();
            assert!(first.ran && !second.ran);
            assert_eq!(second.outcome, "success");
            assert_eq!(std::fs::read_to_string(&path).unwrap(), "first");
        });
    }

    /// JA-03 case 4: the record shows the action was claimed but no outcome was stored. Whether it took effect is
    /// unknown, so it is reported for review and is not run again.
    #[test]
    fn an_interrupted_execution_is_not_rerun_but_reported_for_review() {
        guarded("interrupted", |dir| {
            let executor = Executor::with_records_dir(dir.join("records"));
            let path = dir.join("work").join("maybe.txt");
            let action = file_action("file.write", dir, &path.to_string_lossy(), Some("x"));
            let scope = vec![dir.join("work")];
            // The crash: a record on disk that says "claimed" with no outcome.
            let record = ExecutionRecord {
                task_id: "task-crash".into(), attempt: 1, action_digest: "d".into(), state: "claimed".into(), outcome: None, claimed_at: 1,
            };
            executor.store(&executor.record_path("task-crash", 1), &record, true).unwrap();
            let result = executor.execute("task-crash", 1, &action, "L0", "d", &EffectivePolicy::default(), &scope, None, 2).unwrap();
            assert_eq!((result.outcome.as_str(), result.ran), ("needs_review", false));
            assert!(!path.exists(), "an interrupted action is never repeated");
        });
    }

    /// A new attempt after a finished one is a new execution: the server decides when that is allowed, not the client.
    #[test]
    fn a_command_runs_without_a_shell() {
        guarded("command", |dir| {
            let executor = Executor::with_records_dir(dir.join("records"));
            let action = Action { kind: "command.exec".into(), params: json!({ "argv": ["/bin/echo", "a;$(touch PWNED)", "b"] }) };
            let scope = vec![dir.join("work")];
            let result = executor.execute("task-cmd", 1, &action, "L0", "d", &EffectivePolicy::default(), &scope, None, 1).unwrap();
            assert_eq!(result.outcome, "success", "{} {:?}", result.reason.as_deref().unwrap_or(""), result.payload);
            assert!(!dir.join("work").join("PWNED").exists(), "arguments must not be interpreted by a shell");
        });
    }

    #[cfg(unix)]
    #[test]
    fn cancelling_a_running_command_reaps_it_without_waiting_for_completion() {
        let cancellation = Cancellation::default();
        let running = cancellation.clone();
        let dir = Sandbox::new("cancel");
        let marker = dir.dir.join("started");
        let marker_arg = marker.clone();
        let worker = std::thread::spawn(move || {
            let mut cmd = Command::new("/bin/sh");
            cmd.args(["-c", r#"touch "$1"; sleep 30"#, "test"]).arg(marker_arg);
            run_command(cmd, &running).unwrap()
        });
        let started = Instant::now();
        while !marker.exists() && started.elapsed() < Duration::from_secs(2) {
            std::thread::sleep(Duration::from_millis(10));
        }
        cancellation.cancel();
        assert!(worker.join().unwrap().is_none());
        assert!(marker.exists());
        assert!(started.elapsed() < Duration::from_secs(3));
    }
}
