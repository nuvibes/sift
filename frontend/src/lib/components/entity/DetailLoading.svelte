<script lang="ts">
	/* A detail page before its thing is here: the head, the tabs, then the wall of its files.
	 *
	 * NOT ON THE GALLERY: it fills the window. Its pieces are there one by one: the head's
	 * placeholder, the tiles and the rows. */
	import { page } from '$app/state';
	import { Loading, RowSkeleton, TileSkeleton, type Crumb } from '$lib/components/common';
	import Pager from '$lib/components/common/Pager.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import { screenBar } from '$lib/components/shell/screen-bar.svelte';
	import type { IconName } from '$lib/design/icons';
	import HeaderLoading from './HeaderLoading.svelte';

	interface Props {
		/** The kind, as `EntityHeader` is told it. */
		kind: string;
		icon: IconName;
		crumbs?: Crumb[];
		under?: boolean;
	}

	let { kind, icon, crumbs, under }: Props = $props();

	const TABS = 8;
	const nowhere = () => {};

	/* History is a list with no wall behind it, so its address draws lines and not tiles. */
	const history = $derived(page.url.searchParams.get('show') === 'history');

	/* A phone's bar stands over a wall and not over a History, and is kept for the wall to come. */
	const bar = Symbol('detail-loading');
	$effect(() => {
		if (phoneWidth.yes && !history) screenBar.publish(bar, { filterable: true });
		return () => screenBar.release(bar);
	});
</script>

<PageFrame {crumbs}>
	{#snippet header()}<HeaderLoading {kind} {icon} tabs={TABS} box {under} />{/snippet}
	<Loading>
		{#if history}<RowSkeleton lead="mark" />{:else}<TileSkeleton />{/if}
	</Loading>
	{#snippet footer()}
		{#if !history}<Pager
				offset={0}
				shown={0}
				total={0}
				loading
				joined={phoneWidth.yes}
				onfirst={nowhere}
				onprevious={nowhere}
				onnext={nowhere}
				onlast={nowhere}
				onjump={nowhere}
			/>{/if}
	{/snippet}
</PageFrame>
