<script lang="ts" module>
	import type { Snippet } from 'svelte';

	/**
	 * How a panel hands the tab line its controls; null on leaving, or the next queue wears them.
	 */
	export type OnTools = (tools: Snippet | null) => void;
</script>

<script lang="ts">
	/* The top of every Organize screen: the trail carries all navigation (nothing on the right),
	 * every screen has a title, and the tabs sit under it with the lit tab's sentence after. */
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import { HeaderSkeleton, Skeleton } from '$lib/components/common';
	import { readStored, writeStored } from '$lib/shell/remembered.svelte';
	import Tabs, { type TabLink } from '$lib/components/common/Tabs.svelte';
	import { titleOf } from '$lib/organize/bands';
	import { tabsFor } from '$lib/organize/bands';
	import { heldBoard } from '$lib/organize/organize.svelte';
	import { needsWiderWindow } from '$lib/organize/wide-only';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import type { IconName } from '$lib/design/icons';

	interface Props {
		/**
		 * The queue this screen belongs to (a detail names its pile); absent for a fixed screen.
		 */
		queue?: string;
		/** The last crumb, and the title of a detail screen. Absent on a queue's own screen. */
		here?: string;
		/** The page's name where the screen is about one THING; see `showTitle`. */
		title?: string;
		icon?: IconName;
		/** Title the page with `title` and `icon`: a screen about one THING, whose name is the page. */
		showTitle?: boolean;
		lede?: Snippet;
		/** The screen's own controls at the row's end: things it does, never a way back. */
		controls?: Snippet;
		/** A band of the screen's own in place of the group's tabs (one person's three states). */
		tabs?: TabLink[];
		/** Which of `tabs` is lit; not `here`, which is the last crumb. */
		current?: string;
		/** The lit tab's count while its list is searched, in place of the board's count of all. */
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

	/* A detail screen fetches the board too, or its middle crumb would read "Organize". */
	/* How tall a queue's line of tabs and its sentence stood when this browser last read the
	   board, by its name: two numbers of pixels and the window's width they were taken at, for
	   the room they keep and nothing else. A height is true only near the width it was measured
	   at, so one taken at another width is not used. */
	const HEAD_ROOM = 'sift.organize.headRoom.';
	const MOST_ROOM = 240;
	const SAME_WIDTH = 40;
	let tabLine = $state<HTMLElement>();
	let ledeLine = $state<HTMLElement>();

	let asked = $state(false);
	$effect(() => {
		void heldBoard.ensure().finally(() => (asked = true));
	});

	/* Opened by its address, before the board is read: the sentence keeps its line, and the tab
	   line too where this browser last saw the queue with one. A hint for the room only: no tab
	   is drawn from it, and the board's answer puts a stale one right. */
	const unread = $derived(
		given === undefined && queue !== undefined && heldBoard.found === null && !asked
	);
	const room = $derived.by(() => {
		if (!unread) return null;
		const kept = (readStored(HEAD_ROOM + queue) ?? '').split(',').map(Number);
		const [tabs, lede, wide] = kept;
		if (kept.length !== 3 || kept.some((one) => !Number.isFinite(one))) return null;
		if (Math.abs(window.innerWidth - wide) > SAME_WIDTH) return null;
		return {
			tabs: Math.min(Math.max(tabs, 0), MOST_ROOM),
			lede: Math.min(Math.max(lede, 0), MOST_ROOM)
		};
	});

	const heldTabs = $derived(room !== null && room.tabs > 0);

	/* The board as last held, which every Organize screen already reads. */
	const queues = $derived(heldBoard.found?.queues ?? []);
	const mine = $derived(queues.find((one) => one.name === queue));

	/* On a phone, not the tabs that could only refuse, but for the one somebody opened; and one tab
	   alone is no line of tabs. */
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

	/* Kept for the next visit by address, each time the board has answered and at each width. */
	$effect(() => {
		if (given !== undefined || queue === undefined || heldBoard.found === null) return;
		void [tabs.length, phoneWidth.yes];
		writeStored(
			HEAD_ROOM + queue,
			`${tabLine?.offsetHeight ?? 0},${ledeLine?.offsetHeight ?? 0},${window.innerWidth}`
		);
	});

	/* Which tab is lit. A screen supplying its own band says so; otherwise it is this queue. */
	const current = $derived(lit ?? queue ?? '');

	/* Titled with the page's word, the one the board and the trail use, so the three agree. */
	const sharing = $derived(queue === undefined ? [] : tabsFor(queues, queue));
	const pageName = $derived(
		mine === undefined
			? undefined
			: titleOf({ lead: sharing[0] ?? mine, queues: sharing.length > 0 ? sharing : [mine] })
	);
	const pageTitle = $derived(showTitle ? (title ?? '') : (here ?? pageName ?? title ?? 'Organize'));
	/* A detail screen wears the glyph of the pile it belongs to. */
	const queueIcon = $derived((sharing[0] ?? mine)?.icon as IconName | undefined);
	const pageIcon = $derived(showTitle ? icon : (icon ?? queueIcon));
</script>

<PageHeader
	title={pageTitle}
	icon={pageIcon}
	controls={tabs.length > 0 || heldTabs ? undefined : controls}
	lede={tabs.length > 0 || !lede ? undefined : measuredLede}
/>

{#snippet measuredLede()}<span class="measured" bind:this={ledeLine}>
		{@render lede?.()}
	</span>{/snippet}

{#if tabs.length > 0}
	<!--
	The tabs under the title, their controls at the line's end, then the lit tab's sentence.
	-->
	<div class="tab-line" bind:this={tabLine}>
		<Tabs {tabs} {current} label={given ? 'What to show' : 'Sections on this page'} />
		<div class="tools">{@render controls?.()}</div>
	</div>
	{#if lede}
		<p class="lede" bind:this={ledeLine}>{@render lede()}</p>
	{/if}
{:else if unread}
	{#if room && heldTabs}
		<!-- The controls stand at this line's end, where they will be once the tabs are here. -->
		<div class="tab-line" style:min-block-size="{room.tabs}px">
			<HeaderSkeleton look="tabs" tabs={2} />
			<div class="tools">{@render controls?.()}</div>
		</div>
	{/if}
	<p class="lede" aria-hidden="true" style:min-block-size={room?.lede ? `${room.lede}px` : null}>
		<Skeleton />
	</p>
{/if}

<style>
	/* The sentence in the header's own place, in a box this can measure. */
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

	/* The tab's controls at the far end of the tab line. */
	.tools {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		margin-inline-start: auto;
	}

	/* The page header's own sentence, in its words and measure, under the tabs it describes. */
	.lede {
		max-width: 60ch;
		margin: var(--space-2) 0 0;
		font: var(--text-body);
		color: var(--sift-ink-3);
	}
</style>
