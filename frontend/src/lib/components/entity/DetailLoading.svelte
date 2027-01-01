<script lang="ts">
	/* NOT ON THE GALLERY: it fills the window. */
	import { page } from '$app/state';
	import Loading from '$lib/components/common/Loading.svelte';
	import RowSkeleton from '$lib/components/common/RowSkeleton.svelte';
	import TileSkeleton from '$lib/components/common/TileSkeleton.svelte';
	import type { Crumb } from '$lib/components/common/Breadcrumbs.svelte';
	import Pager from '$lib/components/common/Pager.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import { screenBar } from '$lib/components/shell/screen-bar.svelte';
	import type { IconName } from '$lib/design/icons';
	import HeaderLoading from './HeaderLoading.svelte';

	interface Props {
		kind: string;
		icon: IconName;
		crumbs?: Crumb[];
		under?: boolean;
	}

	let { kind, icon, crumbs, under }: Props = $props();

	const TABS = 8;
	const nowhere = () => {};

	const history = $derived(page.url.searchParams.get('show') === 'history');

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
