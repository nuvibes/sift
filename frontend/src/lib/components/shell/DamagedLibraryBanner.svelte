<script lang="ts">
	/* NOT ON THE GALLERY: it is drawn only while the server has found damage in its library's
	   database, a condition that cannot be produced on demand. The `ShellBanner` it is made of is
	   on the gallery. */

	/* The one place the app says its library is damaged, and where an admin repairs it. Drawn for
	 * everyone, on the sign-in screen too. It cannot be dismissed: the state lasts until the
	 * library is repaired. Every sentence it says is in `SAID`. */
	import { ShellBanner, Button } from '$lib/components/common';
	import { ApiError } from '$lib/api/client';
	import { writingStopped } from '$lib/shell/health';
	import { session } from '$lib/shell/session.svelte';
	import { askRepair, IDLE, repairState, type Repair } from '$lib/shell/repair';
	import { NOT_ENOUGH_TO_SAY, sayWindow } from '$lib/shell/when';
	import { momentary } from '$lib/tips/greyed';

	const SAID = {
		damaged:
			"Sift found damage in this library's database and has stopped saving anything to it, so nothing more is harmed and your files are untouched.",
		askAdmin: 'An admin can repair the library from this page.',
		press: 'Repair',
		running: (step: string, left: string | null) =>
			`Repairing the library: ${step}${left === null ? '' : `, ${left} left`}. Sift saves nothing until the repair is done.`,
		done: 'The library is repaired. Sift is starting again, and this page comes back by itself. If you signed in after the damage was found, sign in again.',
		failed:
			"The repair didn't finish, so nothing was changed. Restore a saved backup from Settings > Backup and restore.",
		steps: {
			copying: 'copying the library',
			rebuilding: 'rebuilding the library',
			proving: 'checking the rebuilt copy',
			swapping: 'switching to the rebuilt copy'
		} as Record<string, string>
	};

	/* Asked at load and once a minute while nothing runs; every second while a repair runs. */
	const LOOK_EVERY_MS = 60_000;
	const WATCH_EVERY_MS = 1_000;

	let stopped = $state(false);
	let repair = $state<Repair>({ ...IDLE });
	let refused = $state<string | null>(null);
	let pressing = $state(false);

	/* The time left in the words every estimate uses; nothing at all while there is none. */
	function left(seconds: number | null | undefined): string | null {
		const said = sayWindow(seconds, seconds);
		return said === NOT_ENOUGH_TO_SAY ? null : `${said.charAt(0).toLowerCase()}${said.slice(1)}`;
	}

	$effect(() => {
		let live = true;
		let timer: ReturnType<typeof setTimeout> | undefined;
		const look = async () => {
			const [answer, now] = await Promise.all([writingStopped(), repairState()]);
			if (!live) return;
			stopped = answer;
			repair = now;
			timer = setTimeout(
				() => void look(),
				now.state === 'running' ? WATCH_EVERY_MS : LOOK_EVERY_MS
			);
		};
		void look();
		return () => {
			live = false;
			clearTimeout(timer);
		};
	});

	async function press(): Promise<void> {
		pressing = true;
		refused = null;
		try {
			repair = await askRepair();
		} catch (error) {
			refused = error instanceof ApiError ? (error.detail ?? error.message) : null;
		} finally {
			pressing = false;
		}
	}
</script>

{#if repair.state === 'running'}
	<ShellBanner testId="damaged-library-banner">
		{SAID.running(SAID.steps[repair.step ?? ''] ?? SAID.steps.copying, left(repair.seconds_left))}
	</ShellBanner>
{:else if repair.state === 'done'}
	<ShellBanner testId="damaged-library-banner" wraps>{SAID.done}</ShellBanner>
{:else if repair.state === 'failed'}
	<ShellBanner testId="damaged-library-banner">{SAID.failed}</ShellBanner>
{:else if stopped}
	<ShellBanner testId="damaged-library-banner" wraps>
		{SAID.damaged}
		{refused ?? (session.isAdmin ? '' : SAID.askAdmin)}
		{#snippet action()}
			{#if session.isAdmin}
				<Button onclick={press} disabled={momentary(pressing)}>{SAID.press}</Button>
			{/if}
		{/snippet}
	</ShellBanner>
{/if}
