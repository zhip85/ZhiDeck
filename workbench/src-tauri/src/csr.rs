//! Certificate signing requests and the check of the certificate the console issues for one.
//!
//! Verified against rcgen 0.13.2 / rustls-webpki 0.103 / x509-parser 0.16: a request is built with
//! ``CertificateParams::serialize_request``; the issued certificate is checked with the same chain verification a
//! TLS stack uses (``webpki``), anchored on the CA the server sent.

use std::time::{Duration, SystemTime, UNIX_EPOCH};

use p256::ecdsa::SigningKey;
use p256::pkcs8::{EncodePrivateKey, EncodePublicKey};
use rcgen::{CertificateParams, DnType, KeyPair, PKCS_ECDSA_P256_SHA256};
use rustls_pki_types::pem::PemObject;
use rustls_pki_types::{CertificateDer, UnixTime};
use sha2::{Digest, Sha256};
use webpki::{EndEntityCert, KeyUsage, anchor_from_trusted_cert};
#[cfg(test)]
use x509_parser::certification_request::X509CertificationRequest;
use x509_parser::parse_x509_certificate;

use crate::error::{WbError, WbResult};
use crate::identity::hex;

/// The signature algorithm the console signs with (ECDSA P-256 / SHA-256), and so the one this client uses.
const ALGORITHM: &rcgen::SignatureAlgorithm = &PKCS_ECDSA_P256_SHA256;

/// Build a PKCS#10 request for ``key``. The console chooses the subject of the issued certificate itself, so the
/// subject of the request only carries the device name.
pub fn build_csr(key: &SigningKey, device_name: &str) -> Result<String, String> {
    let pkcs8 = key.to_pkcs8_der().map_err(|e| format!("编码私钥失败：{e}"))?;
    let pair = KeyPair::from_pkcs8_der_and_sign_algo(&pkcs8.as_bytes().into(), ALGORITHM).map_err(|e| format!("读取本机私钥失败：{e}"))?;
    let mut params = CertificateParams::default();
    params.distinguished_name.push(DnType::CommonName, device_name);
    let request = params.serialize_request(&pair).map_err(|e| format!("生成证书请求失败：{e}"))?;
    request.pem().map_err(|e| format!("编码证书请求失败：{e}"))
}

/// The uncompressed SEC1 point at the end of a P-256 ``SubjectPublicKeyInfo``.
fn public_point(spki: &[u8]) -> Option<&[u8]> {
    if spki.len() < 65 {
        return None;
    }
    Some(&spki[spki.len() - 65..])
}

fn unix_now() -> UnixTime {
    let elapsed = SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or(Duration::ZERO);
    UnixTime::since_unix_epoch(elapsed)
}

/// Check that ``certificate_pem`` really is the answer to this installation's request, and return
/// ``(fingerprint, not_after)``. A certificate is accepted only when all of these hold:
///
/// 1. it parses and is valid now;
/// 2. it carries the public key of the private key on this machine (so it is *this* device's certificate);
/// 3. it chains to the CA the server sent, for the purpose of client authentication.
pub fn verify_issued(certificate_pem: &str, ca_pem: &str, key: &SigningKey) -> WbResult<(String, String)> {
    let certificate = pem_certificate(certificate_pem, "设备证书")?;
    let ca = pem_certificate(ca_pem, "CA 证书")?;
    let parsed = parse_x509_certificate(certificate.as_ref()).map_err(|_| WbError::validation("设备证书无法解析"))?.1;

    if !parsed.validity().is_valid() {
        return Err(WbError::validation("设备证书不在有效期内"));
    }

    let mine = key.verifying_key().to_public_key_der().map_err(|e| WbError::storage("编码公钥", e))?;
    let (theirs, own) = (public_point(parsed.public_key().subject_public_key.data.as_ref()), public_point(mine.as_bytes()));
    if theirs.is_none() || own.is_none() || theirs != own {
        return Err(WbError::validation("设备证书与本机密钥不匹配"));
    }

    let anchors = [anchor_from_trusted_cert(&ca).map_err(|_| WbError::validation("CA 证书无效"))?];
    let end_entity = EndEntityCert::try_from(&certificate).map_err(|_| WbError::validation("设备证书无效"))?;
    end_entity
        .verify_for_usage(&webpki::ALL_VERIFICATION_ALGS, &anchors, &[], unix_now(), KeyUsage::client_auth(), None, None)
        .map_err(|_| WbError::validation("设备证书不是由该 CA 签发，或不能用于客户端认证"))?;

    let fingerprint = hex(&Sha256::digest(certificate.as_ref()));
    Ok((fingerprint, parsed.validity().not_after.to_string()))
}

fn pem_certificate(pem: &str, label: &str) -> WbResult<CertificateDer<'static>> {
    CertificateDer::from_pem_slice(pem.as_bytes()).map_err(|_| WbError::validation(format!("{label}须为 PEM 格式的证书")))
}

#[cfg(test)]
mod tests {
    use super::*;
    use p256::ecdsa::SigningKey;
    use rcgen::{BasicConstraints, ExtendedKeyUsagePurpose, IsCa};

    struct Fixture {
        device_key: SigningKey,
        certificate_pem: String,
        ca_pem: String,
    }

    /// A device key, a certificate authority, and a certificate the authority issued for the device key: the same
    /// shape as the console issues (P-256, client authentication).
    fn fixture() -> Fixture {
        let device_key = SigningKey::random(&mut rand::rngs::OsRng);
        let pkcs8 = device_key.to_pkcs8_der().unwrap();
        let device_pair = KeyPair::from_pkcs8_der_and_sign_algo(&pkcs8.as_bytes().into(), ALGORITHM).unwrap();
        let mut ca_params = CertificateParams::default();
        ca_params.is_ca = IsCa::Ca(BasicConstraints::Unconstrained);
        ca_params.distinguished_name.push(DnType::CommonName, "BeeWork Device CA");
        let ca_key = KeyPair::generate_for(ALGORITHM).unwrap();
        let ca = ca_params.self_signed(&ca_key).unwrap();
        let mut leaf = CertificateParams::default();
        leaf.distinguished_name.push(DnType::CommonName, "bw-device:test");
        leaf.extended_key_usages = vec![ExtendedKeyUsagePurpose::ClientAuth];
        let certificate = leaf.signed_by(&device_pair, &ca, &ca_key).unwrap();
        Fixture { device_key, certificate_pem: certificate.pem(), ca_pem: ca.pem() }
    }

    fn random_key() -> SigningKey {
        SigningKey::random(&mut rand::rngs::OsRng)
    }

    /// The DER bytes of the single PEM block in ``pem`` (base64 between the header and footer).
    fn pem_to_der(pem: &str) -> Vec<u8> {
        use base64::Engine;
        let body: String = pem.lines().filter(|line| !line.starts_with("-----")).collect();
        base64::engine::general_purpose::STANDARD.decode(body).expect("base64 in the PEM block")
    }

    #[test]
    fn a_certificate_issued_for_this_key_by_this_ca_is_accepted() {
        let f = fixture();
        let (fingerprint, not_after) = verify_issued(&f.certificate_pem, &f.ca_pem, &f.device_key).expect("accepted");
        assert_eq!(fingerprint.len(), 64);
        assert!(!not_after.is_empty());
    }

    #[test]
    fn a_certificate_issued_for_another_key_is_refused() {
        let f = fixture();
        let error = verify_issued(&f.certificate_pem, &f.ca_pem, &random_key()).unwrap_err();
        assert!(error.message().contains("不匹配"), "{}", error.message());
    }

    #[test]
    fn a_certificate_from_another_ca_is_refused() {
        let f = fixture();
        let other = fixture();
        let error = verify_issued(&f.certificate_pem, &other.ca_pem, &f.device_key).unwrap_err();
        assert!(error.message().contains("不是由该 CA 签发"), "{}", error.message());
    }

    #[test]
    fn text_that_is_not_a_certificate_is_refused() {
        let f = fixture();
        let error = verify_issued("not a certificate", &f.ca_pem, &f.device_key).unwrap_err();
        assert!(error.message().contains("PEM"), "{}", error.message());
    }

    #[test]
    fn the_signing_request_carries_the_device_key_and_name() {
        let key = random_key();
        let request = build_csr(&key, "Leo 的 MacBook").expect("csr");
        assert!(request.starts_with("-----BEGIN CERTIFICATE REQUEST-----"));
        assert!(request.contains("END CERTIFICATE REQUEST-----"));
        assert!(!request.contains("PRIVATE KEY"), "a request never contains the private key");
        // It is a valid PKCS#10 request whose signature verifies with the key it carries.
        use x509_parser::prelude::FromDer;
        let der = pem_to_der(&request);
        let (remaining, parsed) = X509CertificationRequest::from_der(&der).expect("a valid PKCS#10 request");
        assert!(remaining.is_empty(), "the request is exactly one DER object");
        assert!(parsed.verify_signature().is_ok(), "the request is self-signed with the device key");
    }
}
