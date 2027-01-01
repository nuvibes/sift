<script lang="ts" module>
	import type { Snippet } from 'svelte';

	export type OnTools = (tools: Snippet | null) => void;
</script>

<script lang="ts">
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import HeaderSkeleton from '$lib/components/common/HeaderSkeleton.svelte';
	import Skeleton from '$lib/components/common/Skeleton.svelte';
	import { rememberRoom, rememberedRoom } from '$lib/shell/remembered.svelte';
	import Tabs, { type TabLink } from '$lib/components/common/Tabs.svelte';
	import { titleOf } from '$lib/organize/bands';
	import { tabsFor } from '$lib/organize/bands';
	import { heldBoard } from '$lib/organize/organize.svelte';
	import { needsWiderWindow } from '$lib/organize/wide-only';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import type { IconName } from '$lib/design/icons';

	interface Props {
		queue?: string;
		here?: string;
		title?: string;
		icon?: IconName;
		showTitle?: boolean;
		lede?: Snippet;
		controls?: Snippet;
		tabs?: TabLink[];
		current?: string;
		litCount?: number;
	}

	let {
		queue,
		here,
		title,
		icon,
		showTitle = false,
		lede,
		controls,
		tabs: given,
		current: lit,
		litCount
	}: Props = $props();

	const HEAD_ROOM = 'organize.head.';
	let tabLine = $state<HTMLElement>();
	let ledeLine = $state<HTMLElement>();

	let asked = $state(false);
	$effect(() => {
		void heldBoard.ensure().finally(() => (asked = true));
	});

	const unread = $derived(
		given === undefined && queue !== undefined && heldBoard.found === null && !asked
	);
	const room = $derived.by(() => {
		const kept = unread ? rememberedRoom(HEAD_ROOM + queue, 2) : null;
		return kept && { tabs: kept[0], lede: kept[1] };
	});

	const heldTabs = $derived(room !== null && room.tabs > 0);

	const queues = $derived(heldBoard.found?.queues ?? []);
	const mine = $derived(queues.find((one) => one.name === queue));

	const offered = $derived.by(() => {
		const all = queue === undefined ? [] : tabsFor(queues, queue);
		if (!phoneWidth.yes) return all;
		const fits = all.filter((one) => one.name === queue || !needsWiderWindow(one.name));
		return fits.length > 1 ? fits : [];
	});
	const tabs = $derived<TabLink[]>(
		given ??
			offered.map((one) => ({
				id: one.name,
				label: one.title,
				href: `/organize/${one.name}`,
				count: one.name === queue && litCount !== undefined ? litCount : (one.count ?? undefined)
			}))
	);

	$effect(() => {
		if (given !== undefined || queue === undefined || heldBoard.found === null) return;
		void [tabs.length, phoneWidth.yes];
		rememberRoom(HEAD_ROOM + queue, tabLine?.offsetHeight ?? 0, ledeLine?.offsetHeight ?? 0);
	});

	const current = $derived(lit ?? queue ?? '');

	const sharing = $derived(queue === undefined ? [] : tabsFor(queues, queue));
	const pageName = $derived(
		mine === undefined
			? undefined
			: titleOf({ lead: sharing[0] ?? mine, queues: sharing.length > 0 ? sharing : [mine] })
	);
	const pageTitle = $derived(showTitle ? (title ?? '') : (here ?? pageName ?? title ?? 'Organize'));
	const queueIcon = $derived((sharing[0] ?? mine)?.icon as IconName | undefined);
	const pageIcon = $derived(showTitle ? icon : (icon ?? queueIcon));
</script>

<PageHeader
	title={pageTitle}
	icon={pageIcon}
	controls={tabs.length > 0 || heldTabs ? undefined : controls}
	lede={unread && !heldTabs ? heldLede : tabs.length > 0 || !lede ? undefined : measuredLede}
/>

{#snippet heldLede()}<span
		class="measured"
		aria-hidden="true"
		style:min-block-size={room?.lede ? `${room.lede}px` : null}
	>
		<Skeleton />
	</span>{/snippet}

{#snippet measuredLede()}<span class="measured" bind:this={ledeLine}>
		{@render lede?.()}
	</span>{/snippet}

{#if tabs.length > 0}
	<div class="tab-line" bind:this={tabLine}>
		<Tabs {tabs} {current} label={given ? 'What to show' : 'Sections on this page'} />
		<div class="tools">{@render controls?.()}</div>
	</div>
	{#if lede}
		<p class="lede" bind:this={ledeLine}>{@render lede()}</p>
	{/if}
{:else if unread}
	{#if room && heldTabs}
		<div class="tab-line" style:min-block-size="{room.tabs}px">
			<HeaderSkeleton look="tabs" tabs={2} />
			<div class="tools">{@render controls?.()}</div>
		</div>
	{/if}
	{#if heldTabs}
		<p class="lede" aria-hidden="true" style:min-block-size={room?.lede ? `${room.lede}px` : null}>
			<Skeleton />
		</p>
	{/if}
{/if}

<style>
	.measured {
		display: block;
	}

	.tab-line {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-3);
		margin-block-start: var(--space-3);
	}

	.tools {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		margin-inline-start: auto;
	}

	.lede {
		max-width: 60ch;
		margin: var(--space-2) 0 0;
		font: var(--text-body);
		color: var(--sift-ink-3);
	}
</style>
