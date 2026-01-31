#![cfg_attr(
    all(not(debug_assertions), target_os = "windows"),
    windows_subsystem = "windows"
)]

use std::sync::Mutex;
use tauri::{Manager, WindowEvent, WindowUrl};
use tauri::api::process::{Command, CommandEvent, CommandChild};
use std::net::TcpStream;
use std::time::Duration;

struct BackendState(Mutex<Option<CommandChild>>);

fn main() {
    tauri::Builder::default()
        .manage(BackendState(Mutex::new(None)))
        .setup(|app| {
            let (mut rx, child) = Command::new_sidecar("sergio_boot")
                .expect("sidecar not found")
                .spawn()
                .expect("failed to start sidecar");

            {
                let state = app.state::<BackendState>();
                let mut guard = state.0.lock().expect("lock failed");
                *guard = Some(child);
            }

            let url = tauri::async_runtime::block_on(async move {
                while let Some(event) = rx.recv().await {
                    if let CommandEvent::Stdout(line) = event {
                        let text = String::from_utf8_lossy(&line).to_string();
                        if let Ok(payload) = serde_json::from_str::<serde_json::Value>(&text) {
                            if let Some(url) = payload.get("url").and_then(|value| value.as_str()) {
                                return url.to_string();
                            }
                        }
                    }
                }
                "http://127.0.0.1:0".to_string()
            });

            wait_for_localhost(&url);
            let parsed_url = url.parse().expect("invalid URL");
            tauri::WindowBuilder::new(app, "main", WindowUrl::External(parsed_url))
                .title("Sergio Mode")
                .build()
                .expect("failed to create window");
            Ok(())
        })
        .on_window_event(|event| {
            if let WindowEvent::CloseRequested { .. } = event.event() {
                let state = event.window().app_handle().state::<BackendState>();
                if let Ok(mut guard) = state.0.lock() {
                    if let Some(mut child) = guard.take() {
                        let _ = child.kill();
                    }
                }
            }
        })
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}

fn wait_for_localhost(url: &str) {
    let port = extract_port(url).unwrap_or(0);
    if port == 0 {
        return;
    }
    let addr = format!("127.0.0.1:{}", port);
    for _ in 0..50 {
        if TcpStream::connect_timeout(&addr.parse().unwrap(), Duration::from_millis(100)).is_ok() {
            return;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
}

fn extract_port(url: &str) -> Option<u16> {
    let parts: Vec<&str> = url.split("://").collect();
    let host_part = if parts.len() > 1 { parts[1] } else { url };
    let host_port = host_part.split('/').next().unwrap_or(host_part);
    let port_str = host_port.split(':').nth(1)?;
    port_str.parse::<u16>().ok()
}
