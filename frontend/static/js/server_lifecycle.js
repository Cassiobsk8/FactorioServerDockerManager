        // Server Settings > Advanced > Server supervision (auto-start, auto-restart, stop timeout).
        (function initServerLifecycle() {
            const form = document.getElementById('server-lifecycle-form');
            if (!form) return;
            const autoStart = document.getElementById('lifecycle-auto-start');
            const autoRestart = document.getElementById('lifecycle-auto-restart');
            const stopTimeout = document.getElementById('lifecycle-stop-timeout');
            const statusBadge = document.getElementById('server-lifecycle-status');

            function showStatus(key, ok) {
                if (!statusBadge) return;
                statusBadge.textContent = t(key);
                statusBadge.className = `badge ${ok ? 'badge-online' : 'badge-offline'}`;
                statusBadge.style.display = '';
            }

            function fill(data) {
                autoStart.checked = Boolean(data.auto_start);
                autoRestart.checked = Boolean(data.auto_restart_on_crash);
                stopTimeout.value = data.stop_timeout ?? 30;
            }

            async function load() {
                try {
                    const res = await fetch('/api/server-lifecycle');
                    if (res.ok) fill(await res.json());
                } catch (err) {
                    // ignore: the form keeps its defaults
                }
            }

            form.addEventListener('submit', async (e) => {
                e.preventDefault();
                try {
                    const res = await fetch('/api/server-lifecycle', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({
                            auto_start: autoStart.checked,
                            auto_restart_on_crash: autoRestart.checked,
                            stop_timeout: Number(stopTimeout.value),
                        }),
                    });
                    const data = await res.json().catch(() => ({}));
                    if (!res.ok) {
                        showStatus('lifecycle.save_failed', false);
                        return;
                    }
                    fill(data);
                    showStatus('lifecycle.saved', true);
                } catch (err) {
                    showStatus('lifecycle.save_failed', false);
                }
            });

            load();
        })();
