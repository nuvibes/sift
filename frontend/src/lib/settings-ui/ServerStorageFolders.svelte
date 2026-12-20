<script lang="ts">
	/* Where Sift keeps its two folders on the computer running it, and moving them, from another
	 * computer. */
	import { onMount } from 'svelte';
	import { Button, Note, Problem, Spinner } from '$lib/components/common';
	import FolderSheet from '$lib/library/FolderSheet.svelte';
	import {
		actThere,
		moveServerStorage,
		readServerStorage,
		type ServerStorage,
		type Wait
	} from '$lib/desktop/server-shell';
	import ActionRow from './ActionRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { formatBytes } from './maintenance-state.svelte';
	import { COPY } from './StorageFolders.search';

	/** Half an hour: a copy across drives of a large library is minutes, not seconds. */
	const MOVE_WAIT_MS = 30 * 60_000;

	interface Props {
		machine: string | null;
		/** How long to wait for Sift to come back, and how the page is loaded then; for the tests. */
		wait?: Wait;
	}

	let { machine, wait = { limitMs: MOVE_WAIT_MS, arrive: () => location.reload() } }: Props =
		$props();

	const WORDS = COPY.server;
	let report = $state<ServerStorage | null>(null);
	let choosing = $state(false);
	let sheet = $state<FolderSheet>();
	let moving = $state(false);
	let problem = $state<string | null>(null);

	onMount(() => {
		void readServerStorage().then((answer) => (report = answer));
	});

	/* No size before the first walk there ends: the word and the working mark, never a 0 B. */
	const unmeasured = $derived(report !== null && report.measured_at === null);
	const REREAD_MS = 1_000;
	$effect(() => {
		if (!report?.measuring) return;
		const again = setTimeout(
			() => void readServerStorage().then((answer) => (report = answer ?? report)),
			REREAD_MS
		);
		return () => clearTimeout(again);
	});

	/* A move that was taken on and then failed: said once Sift is back, from the app's record. */
	const lastFailed = $derived(
		report?.last_move && !report.last_move.ok ? WORDS.lastFailed(report.last_move.refusal) : null
	);

	async function choose() {
		problem = null;
		await sheet?.show();
	}

	async function moveHere(path: string) {
		moving = true;
		problem = null;
		const outcome = await actThere(() => moveServerStorage(path), WORDS.cannot, WORDS.slow, wait);
		/* On ok the page is already loading again from the new run; nothing here is put back. */
		if (outcome.ok) return;
		moving = false;
		problem = outcome.problem;
	}
</script>

<SettingGroup id="library.storage_folders" heading={COPY.name} help={WORDS.help(machine)} />

{#snippet measuring()}<Spinner size={12} /> {COPY.measuring}{/snippet}

{#if report}
	<ActionRow
		label={COPY.library.label}
		help={COPY.library.help(report.data_dir)}
		note={unmeasured ? undefined : formatBytes(report.data_bytes)}
		figure={unmeasured ? measuring : undefined}
		action={COPY.move}
		icon="folder"
		busy={moving}
		disabled={moving}
		onclick={() => void choose()}
	/>

	<ActionRow
		label={COPY.generated.label}
		help={COPY.generated.help(report.cache_dir)}
		note={unmeasured ? undefined : formatBytes(report.cache_bytes)}
		figure={unmeasured ? measuring : undefined}
		action={COPY.move}
		icon="folder"
		busy={moving}
		disabled={moving}
		onclick={() => void choose()}
	/>
{/if}

{#if moving}
	<Note>{WORDS.moving(machine)}</Note>
{/if}
<Problem message={problem ?? lastFailed} />

<!-- That computer's drives, from the top each time: the folders Sift was given are where the
     media is, and the empty folder a library moves into is usually somewhere else. -->
<FolderSheet
	bind:this={sheet}
	bind:open={choosing}
	scope="machine"
	title={WORDS.title}
	help={WORDS.pickerHelp}
	use={WORDS.here}
	onchoose={({ path }) => void moveHere(path)}
/>
