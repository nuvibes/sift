<script lang="ts">
	import { onMount, type Snippet } from 'svelte';
	import {
		fetchSettings,
		refusalOf,
		saveSettings,
		type SettingEntry
	} from '$lib/settings-ui/settings';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import RowSkeleton from '$lib/components/common/RowSkeleton.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import SettingRow from './SettingRow.svelte';
	import PresetGroup from './PresetGroup.svelte';
	import ActionRow from './ActionRow.svelte';
	import RecognitionPane, { openPage, type SubPage } from './RecognitionPane.svelte';
	import { COPY } from './StashBoxes.search';
	import { COPY as POINTER } from './FeatureSwitch.svelte';
	import { explainAbsentRows, hiddenWhile } from '$lib/settings-ui/settings-anchor.svelte';
	import { STASH_SCAN_KEY, type StashBoxes } from './stash-boxes.svelte';
	import { optionsFor } from './control';

	interface Props {
		boxes?: StashBoxes;
		list?: Snippet;
	}

	let { boxes, list }: Props = $props();

	const SECTION = 'Stash-boxes';

	const RULE = 'enrich.';

	const HEADINGS: Record<string, string> = {
		person: 'People',
		site: 'Sites',
		tag: 'Tags',
		asset: 'Files'
	};

	let entries = $state<SettingEntry[]>([]);
	let values = $state<Record<string, unknown>>({});
	let loading = $state(true);
	let loadFailed = $state(false);
	let failure: unknown = $state(null);

	const SWITCH_ORDER = [
		'stash_boxes.auto_box',
		'stash_boxes.duration_tolerance_s',
		'stash_boxes.apply_certain'
	];

	const consentEntry = $derived(entries.find((one) => one.key === STASH_SCAN_KEY));
	const on = $derived(values[STASH_SCAN_KEY] === true);

	$effect(() =>
		explainAbsentRows((key) => {
			if (on || loading || !consentEntry?.label) return null;
			const row =
				key === 'stash-boxes.more'
					? COPY.more.label
					: switches.find((one) => one.key === key)?.label;
			if (!row) return null;
			return { because: hiddenWhile(row, consentEntry.label, POINTER.off), near: consentEntry.key };
		})
	);

	const switches = $derived(
		entries
			.filter((one) => !one.key.startsWith(RULE) && one.key !== STASH_SCAN_KEY)
			.toSorted((a, b) => {
				const at = SWITCH_ORDER.indexOf(a.key);
				const bt = SWITCH_ORDER.indexOf(b.key);
				return (at === -1 ? SWITCH_ORDER.length : at) - (bt === -1 ? SWITCH_ORDER.length : bt);
			})
	);
	const grouped = $derived.by(() => {
		const out = new Map<string, SettingEntry[]>();
		for (const one of entries) {
			if (!one.key.startsWith(RULE)) continue;
			const subject = one.key.slice(RULE.length).split('.')[0];
			const held = out.get(subject);
			if (held) held.push(one);
			else out.set(subject, [one]);
		}
		return [...out];
	});

	const rules = $derived(entries.filter((one) => one.key.startsWith(RULE)));

	function sharedAcross(across: SettingEntry[]): string | null {
		if (across.length === 0) return null;
		const first = String(values[across[0].key] ?? across[0].default ?? '');
		for (const one of across) {
			if (String(values[one.key] ?? one.default ?? '') !== first) return null;
		}
		return first;
	}

	const shared = $derived(sharedAcross(rules));

	const strategies = $derived(rules[0] ? optionsFor(rules[0]) : []);

	onMount(() => void load());

	whenChanged(settingChanges, () => void load());

	let asked = 0;

	async function load() {
		const mine = ++asked;
		const first = entries.length === 0;
		try {
			const sections = await fetchSettings();
			if (mine !== asked) return;
			const section = sections.find((one) => one.name === SECTION);
			[loadFailed, failure] = [section === undefined, null];
			entries = section?.settings ?? [];
			values = Object.fromEntries(entries.map((one) => [one.key, one.value]));
		} catch (error) {
			if (mine === asked && first) [loadFailed, failure] = [true, error];
		} finally {
			if (mine === asked) loading = false;
		}
	}

	async function saveAll(next: string) {
		const before = { ...values };
		const batch = Object.fromEntries(rules.map((one) => [one.key, next]));
		values = { ...values, ...batch };
		try {
			await saveSettings(batch);
		} catch (error) {
			values = before;
			toasts.show(refusalOf(error), { tone: 'error', failure: error });
		}
	}

	async function save(key: string, next: unknown) {
		const before = values[key];
		values = { ...values, [key]: next };
		try {
			await saveSettings({ [key]: next });
		} catch (error) {
			values = { ...values, [key]: before };
			toasts.show(refusalOf(error), { tone: 'error', failure: error });
		}
	}

	const usable = $derived(
		(boxes?.items ?? []).filter((box) => box.enabled && box.has_key && box.key_ready)
	);
	const line = $derived.by((): string | null => {
		if (!on) return consentEntry ? COPY.status.off : null;
		const items = boxes?.items ?? [];
		if (items.length === 0) return null;
		if (!items.some((box) => box.enabled)) return COPY.status.allOff;
		if (usable.length === 0) return COPY.status.noKey;
		return COPY.status.ready(usable.map((box) => box.name));
	});

	const morePage: SubPage = $derived({
		title: COPY.more.label,
		keys: switches.map((entry) => entry.key),
		body: moreSettings
	});
	const pages = $derived(on && switches.length > 0 ? [morePage] : []);
</script>

{#snippet moreSettings()}
	<SettingGroup>
		{#each switches as entry (entry.key)}
			<SettingRow
				{entry}
				value={values[entry.key]}
				onchange={(next: unknown) => void save(entry.key, next)}
			/>
		{/each}
	</SettingGroup>
{/snippet}

<section aria-label="Stash-box settings">
	{#if loading}
		<Loading><RowSkeleton look="setting" rows={12} /></Loading>
	{:else if loadFailed}
		<Problem {failure} message="Sift couldn't load these settings. Reload the page to try again." />
	{:else}
		<RecognitionPane
			id="stash-boxes.status"
			{on}
			status={line}
			statusReady={on && usable.length > 0}
			task="enrichment"
			{pages}
		>
			{#snippet consent()}
				{#if consentEntry}
					<SettingRow
						entry={consentEntry}
						value={values[STASH_SCAN_KEY]}
						onchange={(next: unknown) => void save(STASH_SCAN_KEY, next)}
					/>
				{/if}
			{/snippet}
			{#snippet rows()}
				{#if on && switches.length > 0}
					<ActionRow
						id="stash-boxes.more"
						label={COPY.more.label}
						help={COPY.more.help}
						action={COPY.more.action}
						onclick={() => openPage(morePage)}
					/>
				{/if}
			{/snippet}
			{#snippet always()}
				{@render list?.()}
				{#if rules.length > 0}
					<PresetGroup
						heading="Stash-box fields"
						help="Choose what Sift does with each detail from a stash-box."
						label="For every field"
						masterHelp="Use the same setting for every detail."
						options={strategies}
						{shared}
						onchoose={(next) => void saveAll(next)}
						pageTitle="Stash-box fields"
						editLabel="Choose for each field"
						keys={rules.map((entry) => entry.key)}
					>
						{#each grouped as [subject, forSubject] (subject)}
							<SettingGroup heading={HEADINGS[subject] ?? subject}>
								{#each forSubject as entry (entry.key)}
									<SettingRow
										{entry}
										value={values[entry.key]}
										showHelp={false}
										onchange={(next: unknown) => void save(entry.key, next)}
									/>
								{/each}
							</SettingGroup>
						{/each}
					</PresetGroup>
				{/if}
			{/snippet}
		</RecognitionPane>
	{/if}
</section>
