//! Sealing of the device private key at rest.
//!
//! The key file is encrypted with AES-GCM under a per-installation random key. That key is kept in a file next to
//! the data, readable only by the current OS user. This protects against a copied data directory (the key file has
//! a different permission and the sealed key does not travel with it alone) and against partial-disk disclosure; it
//! is not a claim of hardware-backed protection. The private key never leaves the process unsealed.

use std::fs;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

use aes_gcm::aead::{Aead, KeyInit, Payload};
use aes_gcm::Aes256Gcm;
use rand::RngCore;
use sha2::{Digest, Sha256};

use super::error::{WbError, WbResult};

pub struct Sealer {
    root: PathBuf,
}

impl Sealer {
    /// A sealer whose key material lives in ``root`` (created on first use).
    pub fn new(root: PathBuf) -> Self {
        Self { root }
    }

    fn key_path(&self) -> PathBuf {
        self.root.join(".device-key-seal")
    }

    fn sealing_key(&self) -> WbResult<[u8; 32]> {
        let path = self.key_path();
        match fs::read(&path) {
            Ok(bytes) if bytes.len() == 32 => {
                let mut key = [0u8; 32];
                key.copy_from_slice(&bytes);
                Ok(key)
            }
            Ok(_) => Err(WbError::storage("读取密钥封存材料", "文件损坏")),
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                let mut key = [0u8; 32];
                rand::thread_rng().fill_bytes(&mut key);
                fs::create_dir_all(&self.root).map_err(|e| WbError::storage("创建数据目录", e))?;
                let mut options = fs::OpenOptions::new();
                options.write(true).create_new(true);
                #[cfg(unix)]
                {
                    use std::os::unix::fs::OpenOptionsExt;
                    options.mode(0o600);
                }
                let mut file = options.open(&path).map_err(|e| WbError::storage("创建密钥封存材料", e))?;
                std::io::Write::write_all(&mut file, &key).map_err(|e| WbError::storage("写入密钥封存材料", e))?;
                file.sync_all().map_err(|e| WbError::storage("同步密钥封存材料", e))?;
                Ok(key)
            }
            Err(error) => Err(WbError::storage("读取密钥封存材料", error)),
        }
    }

    pub fn seal(&self, plain: &[u8]) -> WbResult<Vec<u8>> {
        let key = self.sealing_key()?;
        let cipher = Aes256Gcm::new_from_slice(&key).map_err(|_| WbError::storage("初始化封存", "密钥长度无效"))?;
        let mut nonce = [0u8; 12];
        rand::thread_rng().fill_bytes(&mut nonce);
        let sealed = cipher
            .encrypt(&nonce.into(), Payload { msg: plain, aad: b"beework-workbench-device-key" })
            .map_err(|_| WbError::storage("封存私钥", "加密失败"))?;
        let mut out = Vec::with_capacity(1 + nonce.len() + sealed.len());
        out.push(1u8);
        out.extend_from_slice(&nonce);
        out.extend_from_slice(&sealed);
        Ok(out)
    }

    pub fn unseal(&self, sealed: &[u8]) -> WbResult<Vec<u8>> {
        if sealed.len() < 1 + 12 + 16 || sealed[0] != 1 {
            return Err(WbError::storage("解封私钥", "封存数据格式无效"));
        }
        let key = self.sealing_key()?;
        let cipher = Aes256Gcm::new_from_slice(&key).map_err(|_| WbError::storage("初始化封存", "密钥长度无效"))?;
        let mut nonce = [0u8; 12];
        nonce.copy_from_slice(&sealed[1..13]); // the length was checked above
        cipher
            .decrypt(&nonce.into(), Payload { msg: &sealed[13..], aad: b"beework-workbench-device-key" })
            .map_err(|_| WbError::storage("解封私钥", "封存材料与本机不匹配"))
    }
}

/// Where this installation keeps its state (identity, seal, execution records). Overridable with
/// ``ZHIDECK_WORKBENCH_DATA_DIR`` for tests, so that no test touches a real profile.
pub fn data_dir() -> PathBuf {
    static DIR: OnceLock<PathBuf> = OnceLock::new();
    DIR.get_or_init(|| {
        if let Some(dir) = std::env::var_os("ZHIDECK_WORKBENCH_DATA_DIR")
            .or_else(|| std::env::var_os("BEEWORK_WORKBENCH_DATA_DIR"))
        {
            return PathBuf::from(dir);
        }
        directories::ProjectDirs::from("dev", "beework", "BeeWork Workbench")
            .map(|dirs| dirs.data_local_dir().to_path_buf())
            .unwrap_or_else(|| std::env::temp_dir().join("beework-workbench"))
    })
    .clone()
}

/// Digest used for identifiers that must not reveal their input (execution records are keyed by it).
pub fn short_digest(value: &str) -> String {
    let digest = Sha256::digest(value.as_bytes());
    digest.iter().take(16).map(|b| format!("{b:02x}")).collect()
}

/// Check that ``candidate`` is inside ``root`` by real paths. For a path that does not exist yet, the nearest
/// existing ancestor decides, and the part below it must not climb back out with ``..``.
pub fn inside(root: &Path, candidate: &Path) -> bool {
    let Ok(root) = fs::canonicalize(root) else {
        return false;
    };
    if let Ok(candidate) = fs::canonicalize(candidate) {
        return candidate.starts_with(&root);
    }
    let mut current = candidate.to_path_buf();
    let mut below: Vec<std::ffi::OsString> = Vec::new();
    loop {
        let Some(parent) = current.parent() else {
            return false;
        };
        if let Ok(real) = fs::canonicalize(parent) {
            return real.starts_with(&root) && !below.iter().any(|part| part == "..");
        }
        if let Some(name) = current.file_name() {
            below.push(name.to_os_string());
        }
        current = parent.to_path_buf();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sealed_data_round_trips_and_is_not_readable_without_the_seal() {
        let dir = std::env::temp_dir().join(format!("wb-seal-test-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&dir).unwrap();
        let sealer = Sealer::new(dir.clone());
        let sealed = sealer.seal(b"a private key").unwrap();
        assert_ne!(&sealed[..], b"a private key");
        assert_eq!(sealer.unseal(&sealed).unwrap(), b"a private key");
        // Tampering with the sealed bytes is detected, not silently decoded.
        let mut tampered = sealed.clone();
        let last = tampered.len() - 1;
        tampered[last] ^= 0x01;
        assert!(sealer.unseal(&tampered).is_err());
        assert!(sealer.unseal(&sealed[..sealed.len() - 1]).is_err());
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn inside_follows_the_real_path_and_refuses_to_climb_out() {
        let root = std::env::temp_dir().join(format!("wb-inside-test-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(root.join("a/b")).unwrap();
        assert!(inside(&root, &root.join("a/b")));
        assert!(inside(&root, &root.join("a/b/new-file.txt")), "a file not created yet");
        assert!(!inside(&root, &root.join("a/../..")), "climbing out with ..");
        assert!(!inside(&root, &root.join("a/../../elsewhere/new.txt")));
        assert!(!inside(&root, &std::env::temp_dir()), "the parent itself");
        std::fs::remove_dir_all(&root).unwrap();
    }
}
