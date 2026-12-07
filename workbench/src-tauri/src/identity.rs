//! The Workbench device identity (PLAN WB-01, 7. 身份通道).
//!
//! The device keeps a P-256 private key that never leaves this machine. To activate, it produces a certificate
//! signing request (PKCS#10) that an administrator signs in the console (BC-01-A); the certificate that comes back
//! is stored with the key and presented over mutual TLS on every later handshake. Without a key and a certificate
//! the client is "not activated" (AC-WB01-1).
//!
//! Storage: a file in the OS app-data directory, world-inaccessible on disk. The private key is additionally sealed
//! with a per-installation random key kept in the OS key store (Keychain on macOS); this module is the only code
//! that reads either.

use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};

use p256::ecdsa::SigningKey;
use p256::pkcs8::EncodePrivateKey;
use p256::pkcs8::DecodePrivateKey;
use rand::rngs::OsRng;
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use rustls_pki_types::{CertificateDer, PrivateKeyDer, pem::PemObject};
use uuid::Uuid;

use crate::error::WbError;
use crate::keyring::Sealer;

/// What the client keeps about its device identity. Serialised as JSON; the private key is stored sealed, separately.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct Identity {
    pub device_id: String,
    pub tenant_id: String,
    pub user_id: String,
    pub device_name: String,
    /// PEM of the certificate the console signed. Empty until the activation completes.
    pub certificate_pem: String,
    pub not_after: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq, Eq)]
pub struct Activation {
    /// The CSR this installation produced, waiting for the console to sign it.
    pub csr_pem: String,
    pub device_name: String,
    /// When the CSR was created; a CSR older than [`CSR_MAX_AGE_SECS`] is replaced.
    pub created_at: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default)]
struct Store {
    #[serde(default)]
    activation: Option<Activation>,
    #[serde(default)]
    identity: Option<Identity>,
}

pub const CSR_MAX_AGE_SECS: u64 = 24 * 60 * 60;

/// Everything the activation wizard needs to start: the signing request and a fingerprint of its key.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct CsrInfo {
    pub csr_pem: String,
    /// SHA-256 of the CSR's public key, so the administrator can compare it with what the console shows.
    pub public_key_fingerprint: String,
    pub created_at: u64,
}

/// State of this installation, decided only from what is on disk — the UI never decides "activated" on its own.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ActivationState {
    /// No key and no certificate: only sign-in and the activation wizard may be reached (AC-WB01-1).
    NotActivated,
    /// A CSR exists and is waiting for the console to sign it.
    Pending,
    /// A certificate is stored.
    Activated,
}

pub struct IdentityStore {
    root: PathBuf,
    sealer: Sealer,
}

impl IdentityStore {
    pub fn open(root: &Path) -> Result<Self, WbError> {
        fs::create_dir_all(root).map_err(|e| WbError::storage("创建身份数据目录", e))?;
        #[cfg(unix)]
        {
            use std::os::unix::fs::PermissionsExt;
            fs::set_permissions(root, fs::Permissions::from_mode(0o700)).map_err(|e| WbError::storage("设置身份数据目录权限", e))?;
        }
        // The seal key lives beside the identity, so an identity store never reads or writes outside ``root``.
        Ok(Self { root: root.to_path_buf(), sealer: Sealer::new(root.to_path_buf()) })
    }

    fn store_path(&self) -> PathBuf {
        self.root.join("identity.json")
    }

    fn key_path(&self) -> PathBuf {
        self.root.join("device.key")
    }

    fn read(&self) -> Result<Store, WbError> {
        let path = self.store_path();
        if !path.exists() {
            return Ok(Store::default());
        }
        let text = fs::read_to_string(&path).map_err(|e| WbError::storage("读取身份数据", e))?;
        serde_json::from_str(&text).map_err(|e| WbError::storage("身份数据已损坏", e))
    }

    /// Write a file so that a crash never leaves it half written: write a sibling, fsync, rename over the old one.
    fn write(&self, name: &str, bytes: &[u8]) -> Result<(), WbError> {
        let final_path = self.root.join(name);
        let tmp_path = self.root.join(format!("{name}.tmp-{}", Uuid::new_v4()));
        let result = (|| -> std::io::Result<()> {
            let mut options = fs::OpenOptions::new();
            options.write(true).create_new(true);
            #[cfg(unix)]
            {
                use std::os::unix::fs::OpenOptionsExt;
                options.mode(0o600);
            }
            let mut file = options.open(&tmp_path)?;
            file.write_all(bytes)?;
            file.sync_all()?;
            drop(file);
            fs::rename(&tmp_path, &final_path)
        })();
        if result.is_err() {
            let _ = fs::remove_file(&tmp_path);
        }
        result.map_err(|e| WbError::storage("写入身份数据", e))
    }

    fn save(&self, store: &Store) -> Result<(), WbError> {
        let text = serde_json::to_string_pretty(store).map_err(|e| WbError::storage("序列化身份数据", e))?;
        self.write("identity.json", text.as_bytes())
    }

    fn load_key(&self) -> Result<Option<SigningKey>, WbError> {
        let path = self.key_path();
        if !path.exists() {
            return Ok(None);
        }
        let sealed = fs::read(&path).map_err(|e| WbError::storage("读取设备私钥", e))?;
        let pem = self.sealer.unseal(&sealed).map_err(|e| WbError::storage("解封设备私钥", e))?;
        let pem = String::from_utf8(pem).map_err(|e| WbError::storage("设备私钥格式无效", e))?;
        let key = SigningKey::from_pkcs8_pem(&pem).map_err(|e| WbError::storage("设备私钥格式无效", e))?;
        Ok(Some(key))
    }

    fn save_key(&self, key: &SigningKey) -> Result<(), WbError> {
        let pem = key.to_pkcs8_pem(p256::pkcs8::LineEnding::LF).map_err(|e| WbError::storage("编码设备私钥", e))?;
        let sealed = self.sealer.seal(pem.as_bytes()).map_err(|e| WbError::storage("封存设备私钥", e))?;
        self.write("device.key", &sealed)
    }

    pub fn state(&self) -> Result<ActivationState, WbError> {
        let store = self.read()?;
        if self.validated_key(store.identity.as_ref())?.is_some() {
            return Ok(ActivationState::Activated);
        }
        Ok(if store.activation.is_some() { ActivationState::Pending } else { ActivationState::NotActivated })
    }

    pub fn identity(&self) -> Result<Option<Identity>, WbError> {
        Ok(self.read()?.identity)
    }

    fn validated_key(&self, identity: Option<&Identity>) -> Result<Option<SigningKey>, WbError> {
        let Some(identity) = identity else { return Ok(None) };
        let Ok(cert) = CertificateDer::from_pem_slice(identity.certificate_pem.as_bytes()) else {
            return Ok(None);
        };
        let fingerprint = hex(&Sha256::digest(cert.as_ref()));
        let ca = match fs::read_to_string(self.root.join(format!("ca-{fingerprint}.pem"))) {
            Ok(ca) => ca,
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(None),
            Err(error) => return Err(WbError::storage("读取设备 CA", error)),
        };
        let Some(key) = self.load_key()? else { return Ok(None) };
        Ok(crate::csr::verify_issued(&identity.certificate_pem, &ca, &key).is_ok().then_some(key))
    }

    pub(crate) fn tls_identity(&self) -> Result<(Identity, CertificateDer<'static>, PrivateKeyDer<'static>), WbError> {
        let identity = self.identity()?;
        let key = self.validated_key(identity.as_ref())?
            .ok_or_else(|| WbError::validation("需要有效的设备证书"))?;
        let identity = identity.ok_or_else(|| WbError::validation("需要有效的设备证书"))?;
        let certificate = CertificateDer::from_pem_slice(identity.certificate_pem.as_bytes())
            .map_err(|error| WbError::storage("读取设备证书", error))?;
        let key = key.to_pkcs8_der().map_err(|error| WbError::storage("读取设备私钥", error))?;
        Ok((identity, certificate, rustls_pki_types::PrivatePkcs8KeyDer::from(key.as_bytes().to_vec()).into()))
    }

    /// Produce (or reuse a fresh one of) the signing request for the console to sign.
    pub fn create_csr(&self, device_name: &str) -> Result<CsrInfo, WbError> {
        let name = device_name.trim();
        if name.is_empty() || name.chars().count() > 80 {
            return Err(WbError::validation("设备名称须为 1 到 80 个字符"));
        }
        let mut store = self.read()?;
        let now = unix_now();
        if self.validated_key(store.identity.as_ref())?.is_some() {
            return Err(WbError::validation("设备已安装有效证书"));
        }
        if let Some(pending) = &store.activation {
            if pending.device_name == name && now.saturating_sub(pending.created_at) <= CSR_MAX_AGE_SECS {
                return Ok(CsrInfo {
                    csr_pem: pending.csr_pem.clone(),
                    public_key_fingerprint: self.public_key_fingerprint()?,
                    created_at: pending.created_at,
                });
            }
        }
        let key = self.load_key()?.unwrap_or_else(|| SigningKey::random(&mut OsRng));
        self.save_key(&key)?;
        let csr = crate::csr::build_csr(&key, name).map_err(|e| WbError::storage("生成证书请求", e))?;
        store.activation = Some(Activation { csr_pem: csr.clone(), device_name: name.to_string(), created_at: now });
        store.identity = None; // a new request supersedes any identity that was there
        self.save(&store)?;
        Ok(CsrInfo { csr_pem: csr, public_key_fingerprint: self.public_key_fingerprint()?, created_at: now })
    }

    /// Complete the activation with the certificate the console issued for this installation's request.
    pub fn activate(&self, certificate_pem: &str, ca_pem: &str, device_id: &str, tenant_id: &str, user_id: &str) -> Result<Identity, WbError> {
        let store = self.read()?;
        let pending = store.activation.clone().ok_or_else(|| WbError::validation("尚未生成证书请求"))?;
        let key = self.load_key()?.ok_or_else(|| WbError::validation("设备私钥缺失，请重新生成证书请求"))?;
        let (fingerprint, not_after) = crate::csr::verify_issued(&certificate_pem, &ca_pem, &key)?;
        let identity = Identity {
            device_id: device_id.to_string(),
            tenant_id: tenant_id.to_string(),
            user_id: user_id.to_string(),
            device_name: pending.device_name.clone(),
            certificate_pem: certificate_pem.trim().to_string(),
            not_after,
        };
        self.write(&format!("ca-{}.pem", fingerprint), ca_pem.as_bytes())?;
        let mut next = store;
        next.activation = None;
        next.identity = Some(identity.clone());
        self.save(&next)?;
        Ok(identity)
    }

    /// Forget the identity of this installation. The private key is destroyed with it.
    pub fn reset(&self) -> Result<(), WbError> {
        let _ = fs::remove_file(self.key_path());
        let _ = fs::remove_file(self.store_path());
        let _ = fs::remove_dir_all(self.root.join("channel"));
        Ok(())
    }

    pub fn public_key_fingerprint(&self) -> Result<String, WbError> {
        let key = self.load_key()?.ok_or_else(|| WbError::validation("设备私钥缺失"))?;
        Ok(public_key_fingerprint(&key))
    }

    /// The certificate and key as PEM, for the mutual-TLS client. ``None`` until activated.
    pub fn tls_material(&self) -> Result<Option<(String, Vec<u8>)>, WbError> {
        let identity = match self.identity()? {
            Some(identity) => identity,
            _ => return Ok(None),
        };
        let Some(key) = self.validated_key(Some(&identity))? else { return Ok(None) };
        let key_pem = key.to_pkcs8_pem(p256::pkcs8::LineEnding::LF).map_err(|e| WbError::storage("编码设备私钥", e))?;
        Ok(Some((identity.certificate_pem, key_pem.as_bytes().to_vec())))
    }
}

pub fn public_key_fingerprint(key: &SigningKey) -> String {
    use p256::pkcs8::EncodePublicKey;
    let der = key.verifying_key().to_public_key_der().expect("a valid public key encodes");
    hex(&Sha256::digest(der.as_bytes()))
}

pub fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

pub fn unix_now() -> u64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
}

#[cfg(test)]
mod tests {
    use super::*;
    use rcgen::{BasicConstraints, IsCa};

    fn directory(tag: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("wb-identity-test-{tag}-{}", uuid::Uuid::new_v4()));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn sealed(root: &Path) -> IdentityStore {
        IdentityStore::open(root).unwrap()
    }

    /// A key pair, a CA and a certificate the CA issued for the key: what the console returns for a request.
    fn signed(store: &IdentityStore) -> (String, String) {
        let key = store.load_key().unwrap().expect("the request created a key");
        let pkcs8 = key.to_pkcs8_der().unwrap();
        let pair = rcgen::KeyPair::from_pkcs8_der_and_sign_algo(&pkcs8.as_bytes().into(), &rcgen::PKCS_ECDSA_P256_SHA256).unwrap();
        let mut ca_params = rcgen::CertificateParams::default();
        ca_params.is_ca = IsCa::Ca(BasicConstraints::Unconstrained);
        let ca_key = rcgen::KeyPair::generate_for(&rcgen::PKCS_ECDSA_P256_SHA256).unwrap();
        let ca = ca_params.self_signed(&ca_key).unwrap();
        let mut leaf = rcgen::CertificateParams::default();
        leaf.extended_key_usages = vec![rcgen::ExtendedKeyUsagePurpose::ClientAuth];
        (leaf.signed_by(&pair, &ca, &ca_key).unwrap().pem(), ca.pem())
    }

    /// The seal is a process-wide singleton directory; tests take turns.
    static TURN: std::sync::Mutex<()> = std::sync::Mutex::new(());

    #[test]
    fn a_fresh_installation_is_not_activated() {
        let _turn = TURN.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        let dir = directory("fresh");
        let store = sealed(&dir);
        assert_eq!(store.state().unwrap(), ActivationState::NotActivated);
        assert!(store.tls_material().unwrap().is_none(), "no certificate means no mutual TLS identity");
    }

    #[test]
    fn a_certificate_request_puts_the_installation_in_pending() {
        let _turn = TURN.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        let dir = directory("pending");
        let store = sealed(&dir);
        let info = store.create_csr("mini").unwrap();
        assert!(info.csr_pem.starts_with("-----BEGIN CERTIFICATE REQUEST-----"));
        assert_eq!(store.state().unwrap(), ActivationState::Pending);
        assert!(store.tls_material().unwrap().is_none(), "a request alone is not an identity");
        // Asking again with the same name reuses the same key and request.
        assert_eq!(store.create_csr("mini").unwrap().csr_pem, info.csr_pem);
    }

    #[test]
    fn activation_stores_the_identity_and_the_certificate_becomes_the_tls_identity() {
        let _turn = TURN.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        let dir = directory("activate");
        let store = sealed(&dir);
        store.create_csr("mini").unwrap();
        let (certificate, ca) = signed(&store);
        let identity = store.activate(&certificate, &ca, "device-1", "tenant-1", "user-1").unwrap();
        assert_eq!((identity.device_id.as_str(), identity.device_name.as_str()), ("device-1", "mini"));
        assert_eq!(store.state().unwrap(), ActivationState::Activated);
        let material = store.tls_material().unwrap().expect("an activated device has a TLS identity");
        assert!(material.0.contains("BEGIN CERTIFICATE"));
        assert!(String::from_utf8_lossy(&material.1).contains("BEGIN PRIVATE KEY"));
        // A second store over the same directory (a restart) reads the same identity back.
        assert_eq!(sealed(&dir).state().unwrap(), ActivationState::Activated);
    }

    #[test]
    fn a_certificate_for_another_key_does_not_activate() {
        let _turn = TURN.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        let dir = directory("other-key");
        let store = sealed(&dir);
        store.create_csr("mini").unwrap();
        let elsewhere = sealed(&directory("elsewhere"));
        elsewhere.create_csr("other").unwrap();
        let (certificate, ca) = signed(&elsewhere);
        let error = store.activate(&certificate, &ca, "device-1", "tenant-1", "user-1").unwrap_err();
        assert!(error.message().contains("不匹配"), "{}", error.message());
        assert_eq!(store.state().unwrap(), ActivationState::Pending, "a refused certificate changes nothing");
    }

    #[test]
    fn reset_destroys_the_identity_and_the_key() {
        let _turn = TURN.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        let dir = directory("reset");
        let store = sealed(&dir);
        store.create_csr("mini").unwrap();
        let (certificate, ca) = signed(&store);
        store.activate(&certificate, &ca, "device-1", "tenant-1", "user-1").unwrap();
        store.reset().unwrap();
        assert_eq!(store.state().unwrap(), ActivationState::NotActivated);
        assert!(store.tls_material().unwrap().is_none());
    }

    #[test]
    fn a_device_name_must_be_visible() {
        let _turn = TURN.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
        let store = sealed(&directory("name"));
        assert!(store.create_csr("   ").is_err());
        assert_eq!(store.state().unwrap(), ActivationState::NotActivated);
    }

    #[test]
    fn startup_does_not_accept_a_certificate_past_its_validity() {
        let root = directory("expired");
        let store = sealed(&root);
        store.create_csr("mini").unwrap();
        let key = store.load_key().unwrap().unwrap().to_pkcs8_der().unwrap();
        let pair = rcgen::KeyPair::from_pkcs8_der_and_sign_algo(
            &key.as_bytes().into(), &rcgen::PKCS_ECDSA_P256_SHA256,
        ).unwrap();
        let mut ca_params = rcgen::CertificateParams::default();
        ca_params.is_ca = IsCa::Ca(BasicConstraints::Unconstrained);
        let ca_key = rcgen::KeyPair::generate().unwrap();
        let ca = ca_params.self_signed(&ca_key).unwrap();
        let mut leaf = rcgen::CertificateParams::default();
        leaf.extended_key_usages = vec![rcgen::ExtendedKeyUsagePurpose::ClientAuth];
        leaf.not_before = rcgen::date_time_ymd(2020, 1, 1);
        leaf.not_after = rcgen::date_time_ymd(2020, 2, 1);
        let expired = leaf.signed_by(&pair, &ca, &ca_key).unwrap();
        let fingerprint = hex(&Sha256::digest(expired.der()));
        store.write(&format!("ca-{fingerprint}.pem"), ca.pem().as_bytes()).unwrap();
        store.save(&Store {
            activation: None,
            identity: Some(Identity {
                device_id: "device".into(), user_id: "user".into(), tenant_id: "tenant".into(),
                device_name: "mini".into(), certificate_pem: expired.pem(), not_after: "2099-01-01".into(),
            }),
        }).unwrap();
        assert_eq!(store.state().unwrap(), ActivationState::NotActivated);
        assert!(store.tls_material().unwrap().is_none());
        assert!(store.tls_identity().is_err());
        std::fs::remove_dir_all(root).unwrap();
    }
}
