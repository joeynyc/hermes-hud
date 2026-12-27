"""Tests for the profiles collector and panel."""

import os
import socket
import threading
from contextlib import suppress

import pytest
from hermes_hud.collectors import profiles as profiles_collector
from hermes_hud.collectors.profiles import collect_profiles
from hermes_hud.models import ProfileInfo, ProfilesState


class TestProfilesCollector:
    """Test collect_profiles against fake hermes home."""

    def test_finds_default_and_custom_profiles(self, fake_hermes_home):
        profiles = collect_profiles(fake_hermes_home)
        assert profiles.total == 2
        names = [p.name for p in profiles.profiles]
        assert "default" in names
        assert "social" in names

    def test_default_profile_is_marked(self, fake_hermes_home):
        profiles = collect_profiles(fake_hermes_home)
        default = [p for p in profiles.profiles if p.name == "default"][0]
        assert default.is_default is True

    def test_default_profile_reads_config(self, fake_hermes_home):
        profiles = collect_profiles(fake_hermes_home)
        default = [p for p in profiles.profiles if p.name == "default"][0]
        assert default.model == "claude-sonnet-4-20250514"
        assert default.provider == "anthropic"

    def test_custom_profile_reads_config(self, fake_hermes_home):
        profiles = collect_profiles(fake_hermes_home)
        social = [p for p in profiles.profiles if p.name == "social"][0]
        assert social.model == "gemma-4-26b"
        assert social.provider == "custom"
        assert social.base_url == "http://localhost:8081/v1"
        assert social.port == 8081
        assert social.context_length == 32768
        assert social.skin == "ares"

    def test_custom_profile_reads_soul(self, fake_hermes_home):
        profiles = collect_profiles(fake_hermes_home)
        social = [p for p in profiles.profiles if p.name == "social"][0]
        assert "social media assistant" in social.soul_summary.lower()

    def test_custom_profile_session_stats(self, fake_hermes_home):
        profiles = collect_profiles(fake_hermes_home)
        social = [p for p in profiles.profiles if p.name == "social"][0]
        assert social.session_count == 1
        assert social.message_count == 8
        assert social.tool_call_count == 2

    def test_custom_profile_memory_stats(self, fake_hermes_home):
        profiles = collect_profiles(fake_hermes_home)
        social = [p for p in profiles.profiles if p.name == "social"][0]
        assert social.memory_entries == 2
        assert social.memory_chars > 0
        assert social.user_entries == 1

    def test_custom_profile_skills(self, fake_hermes_home):
        profiles = collect_profiles(fake_hermes_home)
        social = [p for p in profiles.profiles if p.name == "social"][0]
        assert social.skill_count == 1

    def test_custom_profile_toolsets(self, fake_hermes_home):
        profiles = collect_profiles(fake_hermes_home)
        social = [p for p in profiles.profiles if p.name == "social"][0]
        assert "web" in social.toolsets
        assert "terminal" in social.toolsets

    def test_custom_profile_api_keys(self, fake_hermes_home):
        profiles = collect_profiles(fake_hermes_home)
        social = [p for p in profiles.profiles if p.name == "social"][0]
        assert "TELEGRAM_BOT_TOKEN" in social.api_keys

    def test_custom_profile_compression(self, fake_hermes_home):
        profiles = collect_profiles(fake_hermes_home)
        social = [p for p in profiles.profiles if p.name == "social"][0]
        assert social.compression_enabled is True
        assert social.compression_model == "gemma-4-26b"

    def test_is_local_detection(self, fake_hermes_home):
        profiles = collect_profiles(fake_hermes_home)
        default = [p for p in profiles.profiles if p.name == "default"][0]
        social = [p for p in profiles.profiles if p.name == "social"][0]
        assert default.is_local is False
        assert social.is_local is True

    @pytest.mark.parametrize(
        ("base_url", "expected_local"),
        [
            ("http://127.0.0.1:8080/v1", True),
            ("http://127.0.0.2:8080/v1", True),
            ("http://[::1]:8080/v1", True),
            ("http://localhost:8080/v1", True),
            ("http://192.0.2.1:8080/v1", False),
            ("http://192.168.1.10:8080/v1", False),
            ("https://api.example.com/v1", False),
            ("", False),
            ("http://[::1", False),
        ],
    )
    def test_profile_url_local_classification(self, base_url, expected_local):
        profile = ProfileInfo(name="configured", provider="openai", base_url=base_url)
        profiles = ProfilesState(profiles=[profile])

        assert profile.is_local is expected_local
        assert profiles.local_profiles() == ([profile] if expected_local else [])
        assert profiles.api_profiles() == ([] if expected_local else [profile])

    def test_profiles_state_properties(self, fake_hermes_home):
        profiles = collect_profiles(fake_hermes_home)
        assert len(profiles.local_profiles()) == 1
        assert len(profiles.api_profiles()) == 1

    def test_default_profile_session_stats(self, fake_hermes_home):
        profiles = collect_profiles(fake_hermes_home)
        default = [p for p in profiles.profiles if p.name == "default"][0]
        assert default.session_count == 3
        assert default.message_count == 45  # 10 + 15 + 20

    def test_capacity_pct_properties(self, fake_hermes_home):
        profiles = collect_profiles(fake_hermes_home)
        social = [p for p in profiles.profiles if p.name == "social"][0]
        assert 0 <= social.memory_capacity_pct <= 100
        assert 0 <= social.user_capacity_pct <= 100

    def test_empty_profiles_dir(self, tmp_path):
        """No profiles subdir — should just return default."""
        hermes = tmp_path / ".hermes"
        hermes.mkdir()
        profiles = collect_profiles(str(hermes))
        assert profiles.total == 1
        assert profiles.profiles[0].name == "default"


HEALTHY = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"


@pytest.fixture
def serve():
    """Start real local servers; each handler gets (connection, stop event)."""
    stop = threading.Event()
    listeners = []

    def start(handler) -> str:
        listener = socket.create_server(("127.0.0.1", 0))
        listeners.append(listener)

        def handle(conn):
            with conn:
                try:
                    conn.recv(65536)
                    handler(conn, stop)
                except OSError:
                    pass  # the client gave up

        def accept():
            while True:
                try:
                    conn, _ = listener.accept()
                except OSError:
                    return
                threading.Thread(target=handle, args=(conn,), daemon=True).start()

        threading.Thread(target=accept, daemon=True).start()
        return f"http://localhost:{listener.getsockname()[1]}/v1"

    yield start
    stop.set()
    for listener in listeners:
        # Wakes accept() on Linux. macOS refuses this on a listening socket;
        # there close() wakes it.
        with suppress(OSError):
            listener.shutdown(socket.SHUT_RDWR)
        listener.close()


def _healthy(conn, stop):
    conn.sendall(HEALTHY)


def _hung(conn, stop):
    stop.wait()


class TestServiceChecks:
    """Live status checks against real local servers."""

    @pytest.fixture
    def collect(self, tmp_path, monkeypatch):
        """Collect profiles given as {name: base_url}; returns the custom ones."""
        monkeypatch.setattr(profiles_collector, "_server_checks", {})

        def run(base_urls, wait, total=10):
            monkeypatch.setattr(profiles_collector, "_SERVER_WAIT_SECONDS", wait)
            monkeypatch.setattr(profiles_collector, "_SERVER_TOTAL_SECONDS", total)
            for name, url in base_urls.items():
                profile_dir = tmp_path / "profiles" / name
                profile_dir.mkdir(parents=True, exist_ok=True)
                (profile_dir / "config.yaml").write_text(f"model:\n  base_url: {url}\n")
            return collect_profiles(str(tmp_path)).profiles[1:]
        return run

    def test_hung_server_is_stopped(self, serve, collect):
        profile, = collect({"a": serve(_hung)}, wait=0.3)
        assert profile.server_status == "stopped"

    def test_dripping_server_is_cut_off_by_total_limit(self, serve, collect):
        """Each byte arrives well within the wait, the whole answer takes 4 s."""
        def drip(conn, stop):
            for byte in HEALTHY:
                conn.sendall(bytes([byte]))
                if stop.wait(0.1):
                    return

        profile, = collect({"a": serve(drip)}, wait=2, total=0.5)
        assert profile.server_status == "stopped"

    def test_answer_in_parts_is_running(self, serve, collect):
        """Every part arrives within the wait, though the whole answer does not."""
        def in_parts(conn, stop):
            stop.wait(0.6)
            conn.sendall(HEALTHY[:17])
            stop.wait(0.6)
            conn.sendall(HEALTHY[17:])

        profile, = collect({"a": serve(in_parts)}, wait=1)
        assert profile.server_status == "running"

    def test_unfinished_check_is_not_repeated(self, serve, collect):
        """Refreshing must not pile up connections to a server that never finishes."""
        release = threading.Event()
        requests = []

        def stuck_at_first(conn, stop):
            requests.append(1)
            if len(requests) == 1:
                release.wait(10)
            else:
                conn.sendall(HEALTHY)

        urls = {"a": serve(stuck_at_first)}
        for _ in range(5):
            profile, = collect(urls, wait=10, total=0.2)
            assert profile.server_status == "stopped"
        assert len(requests) == 1

        # Once the old check has ended, the next refresh asks again
        release.set()
        check, = profiles_collector._server_checks.values()
        check.join(5)
        profile, = collect(urls, wait=10)
        assert profile.server_status == "running"

    def test_mixed_servers_keep_order_and_status(self, serve, collect, tmp_path, monkeypatch):
        systemctl = tmp_path / "bin" / "systemctl"
        systemctl.parent.mkdir()
        systemctl.write_text(
            '#!/bin/sh\ncase "$3" in *-b|*-c) echo active;; *) echo inactive;; esac\n'
        )
        systemctl.chmod(0o755)
        monkeypatch.setenv("PATH", f"{systemctl.parent}{os.pathsep}{os.environ['PATH']}")

        profiles = collect({
            "d": serve(_healthy), "c": serve(_hung), "b": serve(_healthy),
            "a": serve(_hung), "e": "https://api.example.com/v1",
        }, wait=1)
        assert [(p.name, p.server_status, p.gateway_status) for p in profiles] == [
            ("a", "stopped", "inactive"),
            ("b", "running", "active"),
            ("c", "stopped", "active"),
            ("d", "running", "inactive"),
            ("e", "n/a", "inactive"),
        ]

    def test_servers_are_checked_at_the_same_time(self, serve, collect):
        """The servers only answer once all of them have been asked."""
        all_asked = threading.Barrier(5)

        def answer_together(conn, stop):
            try:
                all_asked.wait(5)
            except threading.BrokenBarrierError:
                return
            conn.sendall(HEALTHY)

        profiles = collect({f"p{i}": serve(answer_together) for i in range(5)}, wait=5)
        assert [p.server_status for p in profiles] == ["running"] * 5

    def test_shared_server_is_asked_once(self, serve, collect):
        """A burst of requests could push a slow shared server past the limit."""
        requests = []

        def count(conn, stop):
            requests.append(1)
            conn.sendall(HEALTHY)

        url = serve(count)
        profiles = collect({"a": url, "b": url, "c": url}, wait=5)
        assert [p.server_status for p in profiles] == ["running"] * 3
        assert len(requests) == 1
