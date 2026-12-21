%global debug_package %{nil}
%global __brp_python_bytecompile %{nil}

Name:           flight-overlay
Version:        1.1.0
Release:        1%{?dist}
Summary:        Live Infinite Flight data in a small always-on-top bar
License:        GPL-3.0-or-later
URL:            https://github.com/eldrago4/tuntungsahur
Source0:        flight-overlay-%{version}.tar.gz
BuildArch:      noarch

Requires:       python3
Requires:       python3-gobject
Requires:       python3-cairo
Requires:       gtk3
Recommends:     libayatana-appindicator-gtk3

%description
Shows phase, route progress, altitude, speeds, heading, autopilot, gear,
flaps, COM1 and ATC alerts from Infinite Flight on your phone or tablet,
found on the local network through Infinite Flight Connect.

%prep
%autosetup -n flight-overlay-%{version}

%build

%install
sh packaging/linux/install-tree.sh %{buildroot} %{_prefix}

%files
%license LICENSE
%doc README.md
%{_bindir}/flight-overlay
%{_datadir}/flight-overlay/
%{_datadir}/applications/io.github.eldrago4.tuntungsahur.desktop
%{_datadir}/metainfo/io.github.eldrago4.tuntungsahur.metainfo.xml
%{_datadir}/icons/hicolor/*/apps/io.github.eldrago4.tuntungsahur.*

%changelog
* Mon Dec 21 2026 eldrago4 <tred38434@gmail.com> - 1.1.0-1
- Amber bar on overspeed and stall, altitude counts by single feet, AppImage menu entry

* Mon Dec 21 2026 eldrago4 <tred38434@gmail.com> - 1.0.0-1
- First release
