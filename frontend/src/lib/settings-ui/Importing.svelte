<script lang="ts">
	/* What Scan, Generate and Identify do, each on a page its row's menu opens; and that the
	 * benchmark has not run yet, over the table. */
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
	import { drilldown } from './drilldown.svelte';
	import {
		GENERATE_KEYS,
		SCAN_KEYS,
		fetchBuildSheet,
		type BuildSheet as Sheet
	} from '$lib/library/importing';
	import { Note, SettingLink } from '$lib/components/common';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { COPY } from './Importing.search';

	/* What is in a hover clip. Owned by the server's performance module, a question about the
	   way in. */
	const PREVIEW_SHAPE_KEY = 'performance.preview_shape';

	/* Each page's own address, which its row's menu presses. */
	const PAGES = {
		scan: 'importing.scan-settings',
		generate: 'importing.generate-settings',
		identify: 'importing.identify-settings'
	} as const;

	let entries = $state<Map<string, SettingEntry>>(new Map());
	/* Whether the benchmark has run. */
	let sheet = $state<Sheet | null>(null);
	let generation = 0;
	onMount(() => void load());

	/* As work moves, the benchmark may have run. */
	whenChanged(jobChanges, new WalkingPace(load));

	/* And again when a setting moves somewhere else: this account in a browser, a second window,
	 * or another admin changing one the installation shares. */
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
		} catch {
			// Left as it was. A pane that blanked itself over one dropped request would hide every
			// switch on it, and the switches are the point.
		}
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

	/* Each stage's page, opened by its row's menu and by a link to any row on it: the settings the
	   page holds are claimed, so a link names the setting and the page opens first. */
	function openScan(): void {
		drilldown.open(COPY.scan.pageTitle, scanPage, COPY.edit);
	}
	function openGenerate(): void {
		drilldown.open(COPY.generate.pageTitle, generatePage, COPY.edit);
	}
	function openIdentify(): void {
		drilldown.open(COPY.identify.pageTitle, identifyPage, COPY.edit);
	}
	$effect(() => drilldown.own([PAGES.scan, ...SCAN_KEYS], openScan));
	$effect(() => drilldown.own([PAGES.generate, ...GENERATE_KEYS, PREVIEW_SHAPE_KEY], openGenerate));
	/* Identify's page says where each recognition feature stands, as one group the search finds by
	   name. Each switch is on its feature's own pane (`sections.ts` sends a link to one there). */
	const RECOGNITION_GROUP = 'importing.recognition';
	$effect(() => drilldown.own([PAGES.identify, RECOGNITION_GROUP], openIdentify));
</script>

{#snippet scanPage()}
	<div id={PAGES.scan}>
		{#each rowsFor([...SCAN_KEYS]) as entry (entry.key)}
			<SettingRow {entry} value={entry.value} onchange={(value) => save(entry.key, value)} />
		{/each}
	</div>
{/snippet}

{#snippet generatePage()}
	<div id={PAGES.generate}>
		{#each rowsFor(GENERATE_KEYS) as entry (entry.key)}
			<SettingRow {entry} value={entry.value} onchange={(value) => save(entry.key, value)} />
		{/each}
		<!-- What is IN a hover clip, once there is one. A choice rather than a switch, and it sits
	     under the switches that decide whether a clip exists at all. -->
		{#each rowsFor([PREVIEW_SHAPE_KEY]) as entry (entry.key)}
			<SettingRow {entry} value={entry.value} onchange={(value) => save(entry.key, value)} />
		{/each}
	</div>
{/snippet}

{#snippet identifyPage()}
	<!-- recognition switches -->
	<div id={PAGES.identify}><RecognitionSection /></div>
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
	/* The note stands a group apart from the table under it. */
	.note-block {
		margin-block-end: var(--space-6);
	}
</style>
