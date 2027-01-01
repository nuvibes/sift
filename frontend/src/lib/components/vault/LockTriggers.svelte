<script lang="ts">
	/* NOT ON THE GALLERY: it draws nothing at all. */

	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { api } from '$lib/api/client';
	import { vault } from '$lib/shell/vault.svelte';
	import { watching } from '$lib/player/watching.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { matches } from '$lib/shell/shortcuts';
	import { onInput } from '$lib/shell/person-input';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import {
		APP_LOCK_AFTER_IDLE_KEY,
		APP_LOCK_ENABLED_KEY,
		LOCK_AFTER_IDLE_KEY,
		LOCK_ON_BLUR_KEY,
		LOCK_ON_CLOSE_KEY,
		STRICT_DEFAULTS,
		readVaultPreferences,
		type VaultPreferences
	} from '$lib/shell/vault-preferences';

	let prefs = $state<VaultPreferences>({ ...STRICT_DEFAULTS });

	let idleTimer: ReturnType<typeof setTimeout> | undefined;

	let appLockTimer: ReturnType<typeof setTimeout> | undefined;
	const LOCK_AGAIN_MS = 15_000;

	async function lockNow(why: string, { always = false } = {}) {
		if (!vault.unlocked && !always) return;
		const reached = await vault.lock();
		if (!reached) {
			toasts.show("Sift isn't responding, so other tabs may still show hidden files", {
				tone: 'error'
			});
			return;
		}
		toasts.show(why, { tone: 'info' });
	}

	function armIdleTimer() {
		clearTimeout(idleTimer);
		const minutes = prefs[LOCK_AFTER_IDLE_KEY];
		if (!vault.unlocked || minutes <= 0) return;
		if (watching.anything) return;
		idleTimer = setTimeout(
			() => void lockNow("Hidden is locked because you haven't used Sift for a while."),
			minutes * 60_000
		);
	}

	let inUseTimer: ReturnType<typeof setInterval> | undefined;

	const MOST_BETWEEN_READS_MS = 60_000;

	function keepInUse() {
		clearInterval(inUseTimer);
		inUseTimer = undefined;
		const minutes = prefs[LOCK_AFTER_IDLE_KEY];
		if (!vault.unlocked || minutes <= 0 || !watching.anything) return;
		const every = Math.min(MOST_BETWEEN_READS_MS, (minutes * 60_000) / 2);
		inUseTimer = setInterval(() => {
			vault.load().catch(() => {});
		}, every);
	}

	async function lockSiftNow() {
		try {
			await api.post('/auth/lock');
		} catch {
			clearTimeout(appLockTimer);
			appLockTimer = setTimeout(() => void lockSiftNow(), LOCK_AGAIN_MS);
			return;
		}
		vault.sessionLocked();
		await goto('/locked', { replace: true });
	}

	function armAppLockTimer() {
		clearTimeout(appLockTimer);
		const minutes = prefs[APP_LOCK_AFTER_IDLE_KEY];
		if (!prefs[APP_LOCK_ENABLED_KEY] || !vault.pinSet || minutes <= 0) return;
		if (watching.anything) return;
		appLockTimer = setTimeout(() => void lockSiftNow(), minutes * 60_000);
	}

	function onActivity() {
		armIdleTimer();
		armAppLockTimer();
	}

	function onLeft() {
		if (prefs[LOCK_ON_BLUR_KEY]) void lockNow('Hidden is locked because you left Sift.');
	}

	function onVisibilityChange() {
		if (document.visibilityState === 'hidden' && prefs[LOCK_ON_BLUR_KEY]) {
			void lockNow('Hidden is locked because you left the tab.');
		}
	}

	function onPageHide() {
		if (!prefs[LOCK_ON_CLOSE_KEY] || !vault.unlocked) return;
		void vault.lock({ keepalive: true });
	}

	whenChanged(settingChanges, () => {
		void (async () => {
			prefs = await readVaultPreferences();
			armIdleTimer();
			armAppLockTimer();
			keepInUse();
		})();
	});

	onMount(() => {
		const unlisten = onInput(onActivity);

		void (async () => {
			const loaded = await readVaultPreferences();
			prefs = loaded;
			await vault.load();
			armIdleTimer();
			armAppLockTimer();
			keepInUse();
		})();

		return () => {
			clearTimeout(idleTimer);
			clearTimeout(appLockTimer);
			clearInterval(inUseTimer);
			unlisten();
		};
	});

	$effect(() => {
		void vault.unlocked;
		void watching.anything;
		armIdleTimer();
		armAppLockTimer();
		keepInUse();
	});

	function onKeydown(event: KeyboardEvent) {
		if (matches(event, 'vault.panicLock')) {
			event.preventDefault();
			void lockNow('Hidden is locked.', { always: true });
		}
	}
</script>

<svelte:window onkeydown={onKeydown} onpagehide={onPageHide} onblur={onLeft} />
<svelte:document onvisibilitychange={onVisibilityChange} />
