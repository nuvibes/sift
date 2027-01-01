<script lang="ts">
	import { faultOr } from '$lib/api/fault';
	import EntityGrid from '$lib/components/entity/EntityGrid.svelte';
	import UsernameCard from '$lib/components/entity/UsernameCard.svelte';
	import { coverUrl } from '$lib/entity/art';
	import { counted, filesSaid, joinCounts } from '$lib/entity/entity-counts';
	import { usernames, type Username } from '$lib/people/usernames.svelte';
	import type { OnPaging } from '$lib/components/common/Pager.svelte';
	import { onDestroy, untrack } from 'svelte';
	import { page as address } from '$app/state';
	import { anchorIn, rememberAnchor, type PageAsk } from '$lib/grid/anchor';
	import { CardPaging } from '$lib/grid/cards.svelte';
	import { libraryChanges, whenChanged } from '$lib/library/changes.svelte';

	const PAGE = 60;

	let { onpaging }: { onpaging?: OnPaging } = $props();

	let items = $state<Username[]>([]);
	let total = $state(0);
	let loading = $state(true);
	let failed = $state<string | null>(null);

	const paging = new CardPaging(PAGE, 'organize.usernames');
	const path = address.url.pathname;
	let arriving = true;

	$effect(() => {
		onpaging?.(paging.asPager(items.length, total, 'usernames'));
	});
	onDestroy(() => onpaging?.(null));

	async function pageOf(query: PageAsk) {
		const where =
			'from' in query ? { from: query.from, near: query.near } : { offset: query.offset };
		return await usernames.list({ unattached: true, limit: query.limit, ...where });
	}

	async function load() {
		failed = null;
		try {
			const page = await paging.fill(
				'',
				() => items,
				(query) => {
					loading = true;
					return pageOf(query);
				},
				(answer) => ({ rows: answer.items, total: answer.total, offset: answer.offset })
			);
			if (page === null) return;
			items = page.rows;
			total = page.total;
			paging.land(page.offset);
			rememberAnchor(address.url, path, items[0]?.id, page.offset);
		} catch (error) {
			failed = faultOr(error, "Sift couldn't load the usernames. Try again.");
		} finally {
			loading = false;
		}
	}

	$effect(() => {
		void paging.offset;
		void paging.size;
		if (arriving) {
			arriving = false;
			paging.arrive(untrack(() => anchorIn(address.url)));
		}
		untrack(() => void load());
	});

	whenChanged(libraryChanges, () => void load());

	function facts(one: Username): string {
		const files = filesSaid(one.asset_count);
		const where = one.site_name ? `${files} on ${one.site_name}` : files;
		return joinCounts(asking(one), where);
	}

	function asking(one: Username): string {
		return one.name_candidates > 1
			? `${counted(one.name_candidates)} People use this username`
			: 'Nobody has this username yet';
	}

	function markOf(one: Username): { name: string; src: string }[] {
		return one.site_id && one.site_name && one.site_icon
			? [
					{
						name: one.site_name,
						src: coverUrl(`/sites/${one.site_id}`, null, { icon: one.site_icon })
					}
				]
			: [];
	}
</script>

<EntityGrid
	inside
	title="Usernames to assign"
	icon="person_add"
	empty="No usernames to assign. If Sift can't tell who a username belongs to, it appears here."
	drawn={items.length}
	{total}
	{loading}
	{failed}
	measure={paging.cards}
	cardHolds="answers"
	room="usernames"
	page={paging.showing}
>
	{#each items as one (one.id)}
		<UsernameCard {one} detail={facts(one)} sites={markOf(one)} onjoined={() => void load()} />
	{/each}
</EntityGrid>
