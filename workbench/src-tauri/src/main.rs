// Prevents an additional console window on Windows in release builds.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

fn main() {
    env_logger::init();
    if let Err(error) = zhideck_workbench_lib::desktop::run() {
        eprintln!("无法启动 ZhiDeck Workbench：{error}");
        std::process::exit(1);
    }
}
