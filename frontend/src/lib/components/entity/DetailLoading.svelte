<script lang="ts">
	/* A detail page before its thing is here: the head, the tabs, then the wall of its files. */
	import { page } from '$app/state';
	import { Loading, TileSkeleton, type Crumb } from '$lib/components/common';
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

	/* A phone's bar stands over a wall and not over a History, and is kept for the wall to come. */
	const bar = Symbol('detail-loading');
	$effect(() => {
		if (phoneWidth.yes && page.url.searchParams.get('show') !== 'history')
			screenBar.publish(bar, { filterable: true });
		return () => screenBar.release(bar);
	});
</script>

<PageFrame {crumbs}>
	{#snippet header()}<HeaderLoading {kind} {icon} tabs={TABS} box {under} />{/snippet}
	<Loading><TileSkeleton /></Loading>
	{#snippet footer()}
		<Pager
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
		/>
	{/snippet}
</PageFrame>
