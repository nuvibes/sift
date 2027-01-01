<script lang="ts" module>
	import type { Snippet } from 'svelte';
	import { drilldown } from './drilldown.svelte';

	export interface SubPage {
		title: string;
		keys: readonly string[];
		body: Snippet;
		door?: string;
	}

	export const DANGER_HEADING = 'Start over';

	const WHEN_LABEL = 'When to run';

	export function openPage(page: SubPage): void {
		drilldown.open(page.title, page.body, page.door);
	}

	export function runningOn(
		entry: { choices?: unknown[] | null; choice_labels?: string[] | null } | undefined,
		value: string | null | undefined,
		settled?: string | null
	): string {
		if (!value) return '';
		const at = (entry?.choices ?? []).map(String).indexOf(value);
		const label = (at >= 0 ? entry?.choice_labels?.[at] : undefined) ?? value.toUpperCase();
		if (value !== 'auto') return `the ${label}`;
		return settled ? `${label} (${settled})` : label;
	}
</script>

<script lang="ts">
	import SettingGroup from './SettingGroup.svelte';
	import TaskWhen from './TaskWhen.svelte';
	import RecognitionNote from './RecognitionNote.svelte';

	interface Props {
		id: string;
		consent: Snippet;
		on: boolean;
		status: string | null;
		statusReady?: boolean;
		statusCaution?: boolean;
		work?: Snippet;
		setup?: Snippet;
		thorough?: Snippet;
		task: string;
		rows?: Snippet;
		pages?: SubPage[];
		always?: Snippet;
		danger?: Snippet;
	}

	let {
		id,
		consent,
		on,
		status,
		statusReady = false,
		statusCaution = false,
		work,
		setup,
		thorough,
		task,
		rows,
		pages = [],
		always,
		danger
	}: Props = $props();

	$effect(() => {
		const releases = pages.map((page) => drilldown.own(page.keys, () => openPage(page)));
		return () => {
			for (const release of releases) release();
		};
	});
</script>

<SettingGroup {id}>
	{@render consent()}
	{#if status !== null}
		<RecognitionNote {status} ready={statusReady} caution={statusCaution} children={work} />
	{:else}
		{@render work?.()}
	{/if}
	{@render setup?.()}
</SettingGroup>

{#if on || rows}
	<SettingGroup>
		{#if on}
			{@render thorough?.()}
			<TaskWhen {task} label={WHEN_LABEL} />
		{/if}
		{@render rows?.()}
	</SettingGroup>
{/if}

{@render always?.()}

{@render danger?.()}
