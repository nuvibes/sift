<script lang="ts">
	import { onMount } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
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

	const MOVE_WAIT_MS = 30 * 60_000;

	interface Props {
		machine: string | null;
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

	const lastFailed = $derived(
		report?.last_move && !report.last_move.ok ? WORDS.lastFailed(report.last_move.refusal) : null
	);

	const left = $derived(report?.last_move?.left ?? []);

	async function choose() {
		problem = null;
		await sheet?.show();
	}

	async function moveHere(path: string) {
		moving = true;
		problem = null;
		const outcome = await actThere(() => moveServerStorage(path), WORDS.cannot, WORDS.slow, wait);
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
{#if left.length > 0 && !moving}<Note>{COPY.left(left)}</Note>{/if}
<Problem message={problem ?? lastFailed} />

<FolderSheet
	bind:this={sheet}
	bind:open={choosing}
	scope="machine"
	title={WORDS.title}
	help={WORDS.pickerHelp}
	use={WORDS.here}
	onchoose={({ path }) => void moveHere(path)}
/>
