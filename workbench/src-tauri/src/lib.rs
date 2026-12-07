//! BeeWork Workbench core (PLAN WB-01). Modules are added one at a time, each compiled before the next.

pub mod channel;
pub mod csr;
pub mod desktop;
pub mod error;
pub mod executor;
pub mod identity;
pub mod keyring;
pub mod policy;
mod task_worker;
