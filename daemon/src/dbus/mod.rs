//! D-Bus IPC server for JuhRadial MX
//!
//! Implements the org.kde.juhradialmx.Daemon interface for communication
//! with the overlay, settings UI, and Plasma widget.
//!
//! ## Module Layout
//!
//! - `service` - JuhRadialService struct and constructors
//! - `interface` - #[interface] impl with all D-Bus methods/signals/properties
//! - `init` - Service initialization and bus registration

mod init;
mod interface;
mod service;

/// D-Bus interface name
pub const DBUS_INTERFACE: &str = "org.kde.juhradialmx.Daemon";

/// D-Bus object path
pub const DBUS_PATH: &str = "/org/kde/juhradialmx/Daemon";

/// D-Bus bus name
pub const DBUS_NAME: &str = "org.kde.juhradialmx";

// Re-export public API
pub use init::{claim_name, init_dbus_service, init_dbus_service_with_device};
pub use service::{JuhRadialService, SharedDeviceName};

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_dbus_constants() {
        assert_eq!(DBUS_INTERFACE, "org.kde.juhradialmx.Daemon");
        assert_eq!(DBUS_PATH, "/org/kde/juhradialmx/Daemon");
        assert_eq!(DBUS_NAME, "org.kde.juhradialmx");
    }

    #[test]
    fn keyboard_dbus_methods_match_the_settings_contract() {
        use zbus::object_server::Interface;

        let config = crate::config::new_shared_config();
        let haptics =
            crate::hidpp::new_shared_haptic_manager(&crate::config::HapticConfig::default());
        let service = JuhRadialService::new(crate::battery::new_shared_state(), config, haptics);
        let mut xml = String::new();
        service.introspect_to_writer(&mut xml, 0);
        let method = |name: &str| {
            xml.split_once(&format!("<method name=\"{name}\">"))
                .unwrap()
                .1
                .split_once("</method>")
                .unwrap()
                .0
        };
        assert!(method("ListKeyboardTargets").contains("type=\"a(syqs)\""));
        let caps = method("GetKeyboardBacklightCapabilities");
        assert_eq!(caps.matches("type=\"b\"").count(), 3);
    }
}
