<script lang="ts">
	import { onMount } from 'svelte';
	import {
		fetchSettings,
		refusalOf,
		saveSettings,
		type SettingEntry
	} from '$lib/settings-ui/settings';
	import {
		jobChanges,
		settingChanges,
		WalkingPace,
		whenChanged
	} from '$lib/library/changes.svelte';
	import RecognitionSection from './RecognitionSection.svelte';
	import SettingRow from './SettingRow.svelte';
	import { drilldown, filedUnder } from './drilldown.svelte';
	import {
		GENERATE_KEYS,
		SCAN_KEYS,
		fetchBuildSheet,
		type BuildSheet as Sheet
	} from '$lib/library/importing';
	import Note from '$lib/components/common/Note.svelte';
	import SettingLink from '$lib/components/common/SettingLink.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { COPY, SEARCHABLE } from './Importing.search';

	const PREVIEW_SHAPE_KEY = 'performance.preview_shape';

	let entries = $state<Map<string, SettingEntry>>(new Map());
	let sheet = $state<Sheet | null>(null);
	let generation = 0;
	onMount(() => void load());

	whenChanged(jobChanges, new WalkingPace(load));

	whenChanged(settingChanges, () => void load());

	async function load() {
		const mine = generation;
		try {
			const sections = await fetchSettings();
			const all = sections.flatMap((section) => section.settings ?? []);
			const read = await fetchBuildSheet();
			if (mine !== generation) return;
			entries = new Map(all.map((entry) => [entry.key, entry]));
			sheet = read;
		} catch {}
	}

	async function save(key: string, value: unknown) {
		generation += 1;
		const entry = entries.get(key);
		const previous = entry?.value;
		if (entry) entries.set(key, { ...entry, value });
		entries = new Map(entries);
		try {
			await saveSettings({ [key]: value });
			sheet = await fetchBuildSheet();
		} catch (error) {
			if (entry) entries.set(key, { ...entry, value: previous });
			entries = new Map(entries);
			toasts.show(refusalOf(error), { tone: 'error', failure: error });
		}
	}

	function rowsFor(keys: readonly string[]) {
		return keys.map((key) => entries.get(key)).filter((entry) => entry !== undefined);
	}

	function openScan(): void {
		drilldown.open(COPY.scan.pageTitle, scanPage, COPY.edit);
	}
	function openGenerate(): void {
		drilldown.open(COPY.generate.pageTitle, generatePage, COPY.edit);
	}
	function openIdentify(): void {
		drilldown.open(COPY.identify.pageTitle, identifyPage, COPY.edit);
	}
	$effect(() =>
		drilldown.own([...filedUnder(SEARCHABLE, COPY.scan.pageTitle), ...SCAN_KEYS], openScan)
	);
	$effect(() =>
		drilldown.own(
			[...filedUnder(SEARCHABLE, COPY.generate.pageTitle), ...GENERATE_KEYS, PREVIEW_SHAPE_KEY],
			openGenerate
		)
	);
	const RECOGNITION_GROUP = 'importing.recognition';
	$effect(() =>
		drilldown.own(
			[...filedUnder(SEARCHABLE, COPY.identify.pageTitle), RECOGNITION_GROUP],
			openIdentify
		)
	);
</script>

{#snippet scanPage()}
	<div id="importing.scan-settings">
		{#each rowsFor([...SCAN_KEYS]) as entry (entry.key)}
			<SettingRow {entry} value={entry.value} onchange={(value) => save(entry.key, value)} />
		{/each}
	</div>
{/snippet}

{#snippet generatePage()}
	<div id="importing.generate-settings">
		{#each rowsFor(GENERATE_KEYS) as entry (entry.key)}
			<SettingRow {entry} value={entry.value} onchange={(value) => save(entry.key, value)} />
		{/each}
		{#each rowsFor([PREVIEW_SHAPE_KEY]) as entry (entry.key)}
			<SettingRow {entry} value={entry.value} onchange={(value) => save(entry.key, value)} />
		{/each}
	</div>
{/snippet}

{#snippet identifyPage()}
	<div id="importing.identify-settings"><RecognitionSection /></div>
{/snippet}

{#if sheet?.measure_first}
	<div class="note-block">
		<Note tone="info">
			{#if sheet.measuring}
				{COPY.measuring}
			{:else}
				{COPY.notMeasured.said}
				<SettingLink section={COPY.notMeasured.section} setting={COPY.notMeasured.setting}>
					{COPY.notMeasured.link}
				</SettingLink>.
			{/if}
		</Note>
	</div>
{/if}

<style>
	.note-block {
		margin-block-end: var(--space-6);
	}
</style>
