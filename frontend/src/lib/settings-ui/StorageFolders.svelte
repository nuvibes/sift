<script lang="ts">
	import { onMount } from 'svelte';
	import Note from '$lib/components/common/Note.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import ProgressBar from '$lib/components/common/ProgressBar.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import ActionRow from './ActionRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import SaveFolderSection from './SaveFolder.svelte';
	import { bridge, type MoveProgress, type StorageReport } from '$lib/bridge';
	import { formatBytes } from './maintenance-state.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { COPY } from './StorageFolders.search';
	import { explainAbsentRows } from '$lib/settings-ui/settings-anchor.svelte';
	import { offersServer, readServerDesktop, type ServerDesktop } from '$lib/desktop/server-shell';
	import ServerStorageFolders from './ServerStorageFolders.svelte';

	let report = $state<StorageReport | null>(null);
	let moving = $state(false);
	let progress = $state<MoveProgress | null>(null);
	let problem = $state<string | null>(null);
	let left = $state<string[]>([]);

	const offered = bridge.canMoveStorage();
	let desk = $state<ServerDesktop | null>(null);

	$effect(() =>
		explainAbsentRows((key) => {
			const absent =
				(key === 'library.storage_folders' && !offered && !offersServer(desk)) ||
				(key === 'library.save_folder' && !bridge.canChooseDownloadFolder());
			return absent ? { because: COPY.inTheApp } : null;
		})
	);

	onMount(() => {
		if (!offered) {
			void readServerDesktop().then((answer) => (desk = answer));
			return;
		}
		void read();
		return bridge.onStorageProgress((next) => (progress = next));
	});

	async function read() {
		report = await bridge.storage();
	}

	const unmeasured = $derived(report !== null && report.measuredAt === null);
	const REREAD_MS = 1_000;
	$effect(() => {
		if (!report?.measuring) return;
		const again = setTimeout(() => void read(), REREAD_MS);
		return () => clearTimeout(again);
	});

	async function moveIt() {
		moving = true;
		problem = null;
		left = [];
		progress = null;
		try {
			const outcome = await bridge.moveStorage();
			if (outcome.ok) {
				await read();
				left = outcome.left ?? [];
				if (left.length === 0) toasts.show(COPY.moved, { tone: 'success' });
			} else if (outcome.reason !== null) {
				problem = outcome.reason;
			}
		} finally {
			moving = false;
			progress = null;
		}
	}
</script>

{#if offered}
	<SettingGroup id="library.storage_folders" heading={COPY.name} help={COPY.help} />

	{#snippet measuring()}<Spinner size={12} /> {COPY.measuring}{/snippet}

	{#if report}
		<ActionRow
			label={COPY.library.label}
			help={COPY.library.help(report.dataDir)}
			note={unmeasured ? undefined : formatBytes(report.dataBytes)}
			figure={unmeasured ? measuring : undefined}
			action={COPY.move}
			icon="folder"
			busy={moving}
			disabled={moving}
			onclick={() => void moveIt()}
		/>

		<ActionRow
			label={COPY.generated.label}
			help={COPY.generated.help(report.cacheDir)}
			note={unmeasured ? undefined : formatBytes(report.cacheBytes)}
			figure={unmeasured ? measuring : undefined}
			action={COPY.move}
			icon="folder"
			busy={moving}
			disabled={moving}
			onclick={() => void moveIt()}
		/>
	{/if}

	{#if moving}
		<ProgressBar
			value={progress ? progress.copied : null}
			max={progress?.total || 1}
			label={COPY.moving}
		/>
	{/if}

	{#if left.length > 0}<Note>{COPY.left(left)}</Note>{/if}
	<Problem message={problem} />
{:else if offersServer(desk)}
	<ServerStorageFolders machine={desk.machine} />
{/if}

<SaveFolderSection />
