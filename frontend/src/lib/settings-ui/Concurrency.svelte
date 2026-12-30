<script lang="ts">
	/* Performance's settings: Concurrency (one row, its numbers a page behind Edit), and the
	 * step back's two causes with its share, which lower those numbers. */
	import { onMount } from 'svelte';
	import { Button, LabelledRow } from '$lib/components/common';
	import CeilingRow from './CeilingRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import SettingRow from './SettingRow.svelte';
	import { AUTOMATIC } from './ceiling';
	import { drilldown } from './drilldown.svelte';
	import { SettingsPanel } from './panel.svelte';
	import { explainAbsentRows, hiddenBy } from '$lib/settings-ui/settings-anchor.svelte';
	import type { SettingEntry } from '$lib/settings-ui/settings';
	import { COPY, CONCURRENCY_ANCHOR } from './Performance.search';

	/* How much Sift does at the same time, the four numbers on Concurrency's page. */
	const AT_ONCE_KEYS = [
		'performance.worker_count',
		'performance.generation_limit',
		'performance.scan_limit',
		'performance.share_reads_at_once'
	] as const;
	const STEP_BACK = [
		'performance.step_back_while_used',
		'performance.step_back_while_busy',
		'performance.step_back_share'
	];

	const panel = new SettingsPanel();
	onMount(() => void panel.load());

	/* RECOGNITION IS ONE CHOICE OF THREE. Share and Fixed number are the stored answers, and
	 * Automatic is a Share of 0 (as a Fixed number of 0 is: the server takes the share for it). */
	const BUDGET = 'faces.machine_budget';
	const SHARE = 'faces.core_share';
	const FIXED = 'faces.thread_count';
	const FACES_KEYS = [BUDGET, SHARE, FIXED];
	type Mode = 'automatic' | 'share' | 'threads';
	const NUMBER_OF = { automatic: SHARE, share: SHARE, threads: FIXED } as const;

	const mode = $derived.by((): Mode => {
		if (panel.value(BUDGET) === 'threads' && panel.value(FIXED) !== AUTOMATIC) return 'threads';
		return panel.value(SHARE) === AUTOMATIC ? 'automatic' : 'share';
	});
	/* The stored answers with Automatic ahead of them. */
	const choice = $derived.by((): SettingEntry | undefined => {
		const entry = panel.entry(BUDGET);
		return (
			entry && {
				...entry,
				choices: ['automatic', ...(entry.choices ?? [])],
				choice_labels: [COPY.much.automatic, ...(entry.choice_labels ?? [])],
				choice_notes: [COPY.much.automaticNote, ...(entry.choice_notes ?? [])]
			}
		);
	});
	const number = $derived(panel.entry(NUMBER_OF[mode]));

	/** A new answer, starting from the number Automatic uses. */
	function choose(next: Mode): void {
		const key = NUMBER_OF[next];
		const from = next === 'automatic' ? AUTOMATIC : (panel.entry(key)?.automatic?.number ?? 1);
		void panel.saveAll({ [BUDGET]: next === 'threads' ? 'threads' : 'share', [key]: from });
	}

	function open(): void {
		drilldown.open(COPY.much.name, page, COPY.much.edit);
	}
	$effect(() => drilldown.own([...AT_ONCE_KEYS, ...FACES_KEYS], open));
	/* The number the answer above it leaves out: that answer is rung in its place, with why. */
	$effect(() =>
		explainAbsentRows((key) => {
			if ((key !== SHARE && key !== FIXED) || key === NUMBER_OF[mode]) return null;
			const because = hiddenBy(panel.entry(key), choice, mode);
			return because ? { because, near: BUDGET } : null;
		})
	);
</script>

{#snippet page()}
	<SettingGroup heading={COPY.much.atOnce} help={COPY.much.ceilings}>
		{#each panel.pick(...AT_ONCE_KEYS) as entry (entry.key)}
			<CeilingRow
				{entry}
				value={panel.value(entry.key)}
				onchange={(next) => panel.save(entry.key, next)}
			/>
		{/each}
	</SettingGroup>
	<SettingGroup heading={COPY.much.faces} help={COPY.much.facesHelp}>
		{#if choice}
			<SettingRow entry={choice} value={mode} onchange={(next) => choose(next as Mode)} />
		{/if}
		{#if number}
			<CeilingRow
				entry={number}
				value={panel.value(number.key)}
				automatic={mode === 'automatic'}
				why={COPY.much.recognitionWhy}
				onchange={(next) => panel.save(number.key, next)}
			/>
		{/if}
	</SettingGroup>
{/snippet}

{#if panel.pick(...AT_ONCE_KEYS, ...STEP_BACK).length > 0}
	<SettingGroup heading={COPY.much.atOnce}>
		{#if panel.pick(...AT_ONCE_KEYS).length > 0}
			<LabelledRow id={CONCURRENCY_ANCHOR} label={COPY.much.name} help={COPY.much.help}>
				<Button icon="edit" onclick={open} aria-label={COPY.much.editLabel}>
					{COPY.much.edit}
				</Button>
			</LabelledRow>
		{/if}
		{#each panel.pick(...STEP_BACK) as entry (entry.key)}
			<SettingRow
				{entry}
				value={panel.value(entry.key)}
				onchange={(next) => panel.save(entry.key, next)}
			/>
		{/each}
	</SettingGroup>
{/if}
