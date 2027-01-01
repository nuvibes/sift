<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'VerbMenuItems',
		category: 'composition',
		role: 'a declared list of verbs drawn as menu rows',
		basis: 'composes:ContextMenuItem',
		states: ['default']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* DRESSED BY: .item, .ui-menu. ContextMenuItem and ContextMenu style the rows and the surface */
	/* WHY NOT BITS-UI: there is no primitive left here for it to reach. */

	import type { Snippet } from 'svelte';
	import RatingChoices from '$lib/components/common/RatingChoices.svelte';
	import RatingChip from '$lib/components/common/RatingChip.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import PickMenu from '$lib/components/common/PickMenu.svelte';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { menuGroups, type OnAlready, type Verb } from '$lib/components/common/verbs';

	interface Props {
		verbs: readonly Verb[];
		ids: string[];
		subjectId?: string;
		extra?: Snippet;
		extraGrouped?: boolean;
		heading?: string;
	}

	let { verbs, ids, subjectId, extra, extraGrouped = false, heading }: Props = $props();

	function noteOf(verb: Verb): { note?: string } {
		const said = verb.disabled ? (verb.why ?? verb.note) : verb.note;
		return said ? { note: said } : {};
	}

	function actsOn(verb: Verb): string[] {
		return verb.singleOnly && subjectId !== undefined ? [subjectId] : ids;
	}

	const groups = $derived(menuGroups(verbs));

	const destroying = $derived(groups.at(-1)?.[0]?.destructive ? groups.at(-1) : undefined);
	const benign = $derived(destroying ? groups.slice(0, -1) : groups);

	const under = $derived(phoneWidth.yes && destroying ? benign.at(-1) : undefined);
	const over = $derived(under ? benign.slice(0, -1) : benign);

	const fenced = $derived(
		heading !== undefined || benign.length + (extra ? 1 : 0) + (destroying ? 1 : 0) > 1
	);

	async function askAlready(verb: Verb): Promise<Record<string, OnAlready>> {
		return (await verb.pick?.already?.(actsOn(verb))) ?? {};
	}
</script>

{#snippet row(verb: Verb)}
	{#if verb.children}
		<ContextMenuItem
			label={verb.label}
			icon={verb.icon}
			filled={verb.filled ?? false}
			note={verb.note}
		>
			{#each verb.children as child (child.id)}
				{@render row(child)}
			{/each}
		</ContextMenuItem>
	{:else if verb.pick}
		<PickMenu
			label={verb.label}
			icon={verb.icon}
			filled={verb.filled ?? false}
			kind={verb.pick.kind}
			plural={verb.pick.plural}
			ask={verb.pick.ask}
			onpick={(choice) => verb.pick?.pick(actsOn(verb), choice)}
			onunpick={verb.pick.unpick
				? (choice) => verb.pick?.unpick?.(actsOn(verb), choice)
				: undefined}
			already={verb.pick.already ? () => askAlready(verb) : undefined}
			oncreate={verb.pick.create}
			onfinished={verb.pick.finished}
		/>
	{:else}
		<ContextMenuItem
			label={verb.label}
			icon={verb.icon}
			filled={verb.filled ?? false}
			destructive={verb.destructive ?? false}
			disabled={verb.disabled ?? false}
			{...noteOf(verb)}
			onselect={() => verb.run?.(actsOn(verb))}
		/>
	{/if}
{/snippet}

{#snippet top(verb: Verb)}
	{#if verb.children}
		{@render row(verb)}
	{:else if verb.stars && verb.flyout}
		<ContextMenuItem label={verb.label} icon={verb.icon} filled={verb.rating !== null} fit>
			<RatingChoices
				menu
				rating={verb.rating ?? null}
				onpick={(value) => verb.rate?.(actsOn(verb), value)}
			/>
		</ContextMenuItem>
	{:else if verb.stars}
		<div class="rating" role="group" aria-label={verb.label}>
			<span class="what">{verb.label}</span>
			<RatingChip
				rating={verb.rating ?? null}
				onchange={(value) => verb.rate?.(actsOn(verb), value)}
				label={verb.label}
			/>
		</div>
	{:else}
		{@render row(verb)}
	{/if}
{/snippet}

{#snippet run(rows: readonly Verb[], said?: string)}
	{#if fenced}
		<ContextMenuGroup label={said} heading={said !== undefined}>
			{#each rows as verb (verb.id)}
				{@render top(verb)}
			{/each}
		</ContextMenuGroup>
	{:else}
		{#each rows as verb (verb.id)}
			{@render top(verb)}
		{/each}
	{/if}
{/snippet}

{#each over as rows, at (rows[0].id)}
	{@render run(rows, at === 0 ? heading : undefined)}
{/each}
{#if under && destroying}
	{@render run(destroying)}
	{@render run(under, over.length === 0 ? heading : undefined)}
{/if}
{#if extra}
	{#if extraGrouped}
		{@render extra()}
	{:else if fenced}
		<ContextMenuGroup>{@render extra()}</ContextMenuGroup>
	{:else}
		{@render extra()}
	{/if}
{/if}
{#if destroying && !under}
	{@render run(destroying)}
{/if}

<style>
	.rating {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-3);
		padding: var(--space-2) var(--space-3);
	}

	.what {
		font: var(--text-body);
		color: var(--sift-ink);
	}
</style>
