<script lang="ts">
	import { page } from '$app/state';
	import { untrack, type Snippet } from 'svelte';

	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import PanelLoading from '$lib/components/organize/PanelLoading.svelte';
	import Pager, { type PagerProps } from '$lib/components/common/Pager.svelte';
	import OrganizeHeader from '$lib/components/organize/OrganizeHeader.svelte';
	import { ADMINS_ONLY, needsWiderWindow, panelFor, WIDER_WINDOW } from '$lib/organize/panels';
	import { session } from '$lib/shell/session.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { heldBoard, type Board, answered } from '$lib/organize/organize.svelte';
	import { organizeCrumbs, tabsFor } from '$lib/organize/bands';
	import { reloadOnLibraryChange, settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { FACES_WORDS, wordsIn } from '$lib/components/shell/wall-words';

	const name = $derived(page.params.queue ?? '');

	let found = $state<Board | null>(heldBoard.found);
	let failed = $state(false);
	let failure: unknown = $state(null);

	const ready = $derived(found !== null || failed);
	const absent = $derived(found !== null && !found.queues.some((one) => one.name === name));
	const queues = $derived(found?.queues ?? []);
	const here = $derived(queues.find((one) => one.name === name));
	const Panel = $derived(panelFor(name));
	const refused = $derived(session.viewer != null && !session.isAdmin);

	let pager = $state<PagerProps | null>(null);
	const searchedCount = $derived(wordsIn(page.url, FACES_WORDS) && pager ? pager.total : undefined);

	let tools = $state<Snippet | null>(null);

	function drawn(): string[] {
		const tabs = tabsFor(found?.queues ?? [], name).map((one) => one.name);
		return tabs.length > 0 ? tabs : [name];
	}

	async function load() {
		try {
			found = found ? await heldBoard.refreshOnly(drawn()) : await heldBoard.refresh();
			failed = false;
		} catch (error) {
			[failed, failure] = [true, error];
		}
	}

	async function reload(whole = false) {
		try {
			found = whole ? await heldBoard.refresh() : await heldBoard.refreshOnly(drawn());
			failed = false;
		} catch (error) {
			[failed, failure] = [true, error];
		}
	}

	void load();

	let seen = untrack(() => answered.stamp);
	$effect(() => {
		const now = answered.stamp;
		if (now === seen) return;
		seen = now;
		void reload();
	});

	reloadOnLibraryChange(() => reload());

	whenChanged(settingChanges, () => void reload(true));
</script>

<svelte:head><title>{here?.title ?? 'Organize'}</title></svelte:head>

<PageFrame
	footer={pager && (pager.total > 0 || pager.loading) ? pagerFooter : undefined}
	crumbs={organizeCrumbs(found?.queues ?? [], name, undefined)}
>
	{#snippet header()}
		<OrganizeHeader
			queue={name}
			lede={here?.decision || here?.advice ? lede : undefined}
			controls={tools ?? undefined}
			litCount={searchedCount}
		></OrganizeHeader>
	{/snippet}
	{#if refused}
		<p class="quiet">{ADMINS_ONLY}</p>
	{:else if Panel === undefined}
		{#if !ready}
			<PanelLoading of="cards" />
		{:else if failed}
			<Problem {failure} message="Sift couldn't load this page. Try again in a moment." />
		{:else if here === undefined}
			<Empty scope="page" title="Nothing in Organize has that name">
				The address may be mistyped. <a href="/organize">Go back to Organize.</a>
			</Empty>
		{:else}
			<Empty scope="page" title="This version of Sift can't open this page">
				<a href="/organize">Go back to Organize.</a>
			</Empty>
		{/if}
	{:else if absent}
		<Empty scope="page" title="Sift couldn't find that page in Organize">
			Check the address for typos. <a href="/organize">Go back to Organize.</a>
		</Empty>
	{:else if phoneWidth.yes && needsWiderWindow(name)}
		<Empty scope="page" title={WIDER_WINDOW.title}>{WIDER_WINDOW.body}</Empty>
	{:else}
		<Panel
			onpaging={(reported: PagerProps | null) => (pager = reported)}
			ontools={(reported: Snippet | null) => (tools = reported)}
		/>
	{/if}
</PageFrame>

{#snippet lede()}
	{[here?.decision, here?.advice].filter(Boolean).join(' ')}
	{#if here?.aside}
		<span class="aside">{here.aside.said} <a href={here.aside.href}>{here.aside.link}</a></span>
	{/if}
{/snippet}

{#snippet pagerFooter()}
	{#if pager}
		<Pager {...pager} />
	{/if}
{/snippet}

<style>
	.aside {
		display: block;
		margin-block-start: var(--space-2);
	}
</style>
