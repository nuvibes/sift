<script lang="ts">
	import { faultOr } from '$lib/api/fault';
	import Problem from '$lib/components/common/Problem.svelte';
	import { onMount } from 'svelte';
	import { api } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import { fetchSettings, saveSettings, type SettingEntry } from '$lib/settings-ui/settings';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import ActionRow from './ActionRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import SettingRow from './SettingRow.svelte';
	import NamingTemplate from './NamingTemplate.svelte';
	import PaneLede from './PaneLede.svelte';
	import { drilldown } from './drilldown.svelte';
	import { COPY } from './Downloads.search';
	import { drawnOn, explainAbsentRows } from '$lib/settings-ui/settings-anchor.svelte';

	const SECTION = 'Downloads';

	const AT_ONCE = 'download.at_once';

	const GROUPS: { id: string; heading: string; keys: string[] }[] = [
		{
			id: 'downloading',
			heading: COPY.groups.downloading,
			keys: ['download.quality', 'download.remember', 'download.people_from_usernames']
		},
		{
			id: 'limits',
			heading: COPY.groups.limits,
			keys: ['download.skip_smaller_mb', 'download.skip_larger_mb', 'download.min_free_gb']
		},
		{
			id: 'finished',
			heading: COPY.groups.finished,
			keys: ['download.finished_message', 'download.sound', 'download.sound_volume']
		}
	];

	const MORE = [
		'download.at_once',
		'download.bandwidth_kbps',
		'download.pace_ms',
		'download.timeout_seconds',
		'download.retries',
		'download.backoff_seconds'
	];

	const DRAWN_ELSEWHERE = ['download.paused'];

	let entries = $state<SettingEntry[]>([]);

	$effect(() =>
		explainAbsentRows((key) => {
			const label = entries.find((one) => one.key === key)?.label;
			if (!DRAWN_ELSEWHERE.includes(key) || !label) return null;
			return drawnOn(label, { href: '/downloads', label: COPY.downloadsScreen });
		})
	);
	let problem = $state<string | null>(null);

	let workers = $state<number | null>(null);

	async function load() {
		try {
			const sections = await fetchSettings();
			entries = sections.find((one) => one.name === SECTION)?.settings ?? [];
			problem = null;
		} catch (error) {
			problem = faultOr(error, COPY.cannotLoad);
		}
		try {
			const hardware =
				await api.get<components['schemas']['HardwareView']>('/performance/hardware');
			workers = hardware.worker_concurrency;
		} catch {}
	}

	onMount(() => void load());

	whenChanged(settingChanges, () => void load());

	const shown = $derived(
		workers === null
			? entries
			: entries.map((entry) =>
					entry.key === AT_ONCE && entry.automatic_label
						? { ...entry, automatic_label: `${entry.automatic_label} (${workers})` }
						: entry
				)
	);

	function inOrder(keys: string[]): SettingEntry[] {
		return keys
			.map((key) => shown.find((entry) => entry.key === key))
			.filter((entry): entry is SettingEntry => entry !== undefined);
	}

	const unclaimed = $derived.by(() => {
		const named = new Set([...GROUPS.flatMap((group) => group.keys), ...MORE, ...DRAWN_ELSEWHERE]);
		return shown.filter((entry) => !named.has(entry.key));
	});

	const onTheMorePage = $derived([...inOrder(MORE), ...unclaimed]);

	function openMore(): void {
		drilldown.open(COPY.more.title, morePage, COPY.more.open);
	}

	$effect(() => drilldown.own([...MORE, ...unclaimed.map((entry) => entry.key)], openMore));

	async function save(key: string, value: unknown) {
		const before = entries;
		entries = entries.map((one) => (one.key === key ? { ...one, value } : one));
		try {
			await saveSettings({ [key]: value });
		} catch (error) {
			entries = before;
			toasts.show(COPY.notSaved, { tone: 'error', failure: error });
		}
	}
</script>

{#snippet morePage()}
	<SettingGroup help={COPY.more.help}>
		{#each onTheMorePage as entry (entry.key)}
			<SettingRow
				{entry}
				value={entry.value}
				showHelp={true}
				onchange={(next: unknown) => void save(entry.key, next)}
			/>
		{/each}
	</SettingGroup>
{/snippet}

<PaneLede text={COPY.lede} />

<Problem message={problem} />

{#each GROUPS as group (group.id)}
	{@const rows = inOrder(group.keys)}
	{#if rows.length > 0}
		<SettingGroup heading={group.heading}>
			{#each rows as entry (entry.key)}
				<SettingRow
					{entry}
					value={entry.value}
					showHelp={true}
					onchange={(next: unknown) => void save(entry.key, next)}
				/>
			{/each}
		</SettingGroup>
	{/if}
{/each}

<NamingTemplate />

{#if onTheMorePage.length > 0}
	<SettingGroup>
		<ActionRow
			id="downloads.more"
			label={COPY.more.label}
			help={COPY.more.help}
			action={COPY.more.open}
			onclick={openMore}
		/>
	</SettingGroup>
{/if}
