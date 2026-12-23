<script lang="ts">
	/* NOT ON THE GALLERY: it draws nothing at all. Every line of it is a timer or a window event deciding
	   when to ask the server to lock the vault; there is no element and nothing to look at. */

	/*
	 * When the vault shuts by itself. The browser notices; every trigger asks the server to lock,
	 * which is what takes hidden things off the screen. Nothing may fail open: the preferences
	 * start at the strict defaults. Two timers: the short one shuts Hidden, the long one shuts
	 * Sift.
	 */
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

	// Strict, not empty: a trigger firing before the preferences land must lock.
	let prefs = $state<VaultPreferences>({ ...STRICT_DEFAULTS });

	// Only armed while the vault is open.
	let idleTimer: ReturnType<typeof setTimeout> | undefined;

	// Armed whenever the app lock is on: it is about the machine being left alone.
	let appLockTimer: ReturnType<typeof setTimeout> | undefined;
	/* How soon a lock the server did not take is asked for again. */
	const LOCK_AGAIN_MS = 15_000;

	async function lockNow(why: string, { always = false } = {}) {
		// `always` for the panic control: a lock that never landed still marks itself locked here.
		if (!vault.unlocked && !always) return;
		const reached = await vault.lock();
		if (!reached) {
			toasts.show("Sift couldn't be reached, so hidden files may still show in other tabs", {
				tone: 'error'
			});
			return;
		}
		toasts.show(why, { tone: 'info' });
	}

	function armIdleTimer() {
		clearTimeout(idleTimer);
		const minutes = prefs[LOCK_AFTER_IDLE_KEY];
		// Zero means never, honoured exactly.
		if (!vault.unlocked || minutes <= 0) return;
		// WATCHING A VIDEO IS USING SIFT: not armed while something plays (see the effect below).
		if (watching.anything) return;
		idleTimer = setTimeout(
			() => void lockNow("Hidden is locked, because you haven't used Sift for a while."),
			minutes * 60_000
		);
	}

	/*
	 * WATCHING KEEPS HIDDEN OPEN ON THE SERVER TOO. The server shuts Hidden by itself once no
	 * request has come for as long as Lock Hidden after says, and a clip already loaded asks for
	 * nothing while it plays. Any ordinary request on this session counts as use (the live feed's
	 * beat does not), so while something plays one light read of Hidden's state goes, well inside
	 * the setting. It also brings back the server's own answer, should Hidden have shut.
	 */
	let inUseTimer: ReturnType<typeof setInterval> | undefined;

	/* The longest between two reads while something plays; half the setting when that is shorter. */
	const MOST_BETWEEN_READS_MS = 60_000;

	function keepInUse() {
		clearInterval(inUseTimer);
		inUseTimer = undefined;
		const minutes = prefs[LOCK_AFTER_IDLE_KEY];
		if (!vault.unlocked || minutes <= 0 || !watching.anything) return;
		const every = Math.min(MOST_BETWEEN_READS_MS, (minutes * 60_000) / 2);
		inUseTimer = setInterval(() => {
			// A read that did not arrive is not use; the next one tries again.
			vault.load().catch(() => {});
		}, every);
	}

	async function lockSiftNow() {
		// The mark goes on the session row, so every tab and client is shut together.
		try {
			await api.post('/auth/lock');
		} catch {
			// A lock the server did not take is not a lock: ask again until it is taken. Any use
			// of Sift arms the timer afresh, which ends the asking.
			clearTimeout(appLockTimer);
			appLockTimer = setTimeout(() => void lockSiftNow(), LOCK_AGAIN_MS);
			return;
		}
		vault.sessionLocked();
		// The lock screen: nothing on the front page would re-ask.
		await goto('/locked', { replace: true });
	}

	function armAppLockTimer() {
		clearTimeout(appLockTimer);
		const minutes = prefs[APP_LOCK_AFTER_IDLE_KEY];
		// The PIN too: locking an account without one ends at a door with no key. A timer does
		// nothing instead; the panic shortcut signs out.
		if (!prefs[APP_LOCK_ENABLED_KEY] || !vault.pinSet || minutes <= 0) return;
		if (watching.anything) return;
		appLockTimer = setTimeout(() => void lockSiftNow(), minutes * 60_000);
	}

	function onActivity() {
		armIdleTimer();
		armAppLockTimer();
	}

	function onLeft() {
		if (prefs[LOCK_ON_BLUR_KEY]) void lockNow('Hidden is locked, because you left Sift.');
	}

	function onVisibilityChange() {
		// `hidden`: another tab, another window, or the screen locking.
		if (document.visibilityState === 'hidden' && prefs[LOCK_ON_BLUR_KEY]) {
			void lockNow('Hidden is locked, because you left the tab.');
		}
	}

	function onPageHide() {
		if (!prefs[LOCK_ON_CLOSE_KEY] || !vault.unlocked) return;
		// `keepalive` lets the request outlive the closing page.
		void vault.lock({ keepalive: true });
	}

	/* Re-armed whenever these move; without the launch lock, which is about a tab being opened. */
	whenChanged(settingChanges, () => {
		void (async () => {
			prefs = await readVaultPreferences();
			armIdleTimer();
			armAppLockTimer();
			keepInUse();
		})();
	});

	onMount(() => {
		/* A key, a press or a scroll is somebody being here (`person-input.ts`). */
		const unlisten = onInput(onActivity);

		void (async () => {
			/* The launch lock is the layout's (`lockOnLaunch`). */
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

	// Re-armed when Hidden opens or shuts or the preferences land. Reading `watching.anything` is
	// what starts the clock from the moment playback stops.
	$effect(() => {
		void vault.unlocked;
		void watching.anything;
		armIdleTimer();
		armAppLockTimer();
		keepInUse();
	});

	/*
	 * The panic control, from anywhere, even a text box. Not Escape, which people press constantly.
	 */
	function onKeydown(event: KeyboardEvent) {
		// The registry turns down Alt for every shortcut.
		if (matches(event, 'vault.panicLock')) {
			event.preventDefault();
			void lockNow('Hidden is locked.', { always: true });
		}
	}
</script>

<!-- `blur` too: switching to another application leaves the tab visible. -->
<svelte:window onkeydown={onKeydown} onpagehide={onPageHide} onblur={onLeft} />
<svelte:document onvisibilitychange={onVisibilityChange} />
