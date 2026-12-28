<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->
<script lang="ts">
	/* The things a group of guests was given, or which guest would lose which: the first few by name,
	 * each a way to it, and the rest read a page at a time. */
	import { untrack } from 'svelte';
	import { readTo } from '$lib/api/read-to';
	import { DataRow, DataRows, Problem, ShowMore } from '$lib/components/common';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import type { GroupThing, GroupThings } from '$lib/library/guest-groups';
	import { GROUPS } from './Users.search';
	import { grantedHref, groupThingName } from './user-grants.svelte';

	interface Props {
		/** Reads a page: the group, and which of the two lists, are the caller's. */
		read: (limit: number, offset: number) => Promise<GroupThings>;
		/** What the list is, for a screen reader. */
		label: string;
	}

	let { read, label }: Props = $props();

	const PAGE = 50;

	let items = $state.raw<GroupThing[]>([]);
	let total = $state(0);
	let loaded = $state(false);
	let failed = $state(false);
	let failure = $state<unknown>(null);

	const steps = new FirstFew(() => total, {
		held: () => items.length,
		fetch: readAsFar
	});

	let turn = 0;

	/** Reads the first `wanted`, at least a page: a list somebody opened stays as far open. */
	async function readAsFar(wanted: number): Promise<void> {
		const mine = (turn += 1);
		let place = 0;
		try {
			const page = await readTo(
				(offset, limit) => read(limit, offset),
				// By its place: a thing in Hidden comes with no id.
				() => String(place++),
				Math.max(PAGE, wanted)
			);
			if (mine !== turn) return;
			items = page.items;
			total = page.total;
			loaded = true;
			failed = false;
		} catch (error) {
			if (mine === turn) [failed, failure] = [true, error];
		}
	}

	/* Read again whenever the caller hands another reader: another group, or a grant that moved. */
	$effect(() => {
		void read;
		untrack(() => void readAsFar(items.length));
	});

	const rows = $derived(steps.of(items).map((thing, at) => ({ thing, at })));
</script>

{#if failed}
	<Problem {failure} message={GROUPS.thingsNotLoaded} />
{:else if loaded}
	<DataRows items={rows} key={(row: { at: number }) => String(row.at)} {label} edges>
		{#snippet row({ thing }: { thing: GroupThing; at: number })}
			{@const href = grantedHref(thing.kind, thing)}
			<DataRow compact>
				<span class="thing">
					{#if href}<a class="name" {href}>{groupThingName(thing)}</a>{:else}<span class="name">
							{groupThingName(thing)}
						</span>{/if}
					<span class="detail">
						{thing.guest
							? GROUPS.lostBy(thing.guest)
							: thing.effect === 'share'
								? GROUPS.shared
								: GROUPS.restricted}
					</span>
				</span>
			</DataRow>
		{/snippet}
	</DataRows>
	<ShowMore of={steps} noun="things" />
{/if}

<style>
	.thing {
		display: flex;
		flex-direction: column;
		min-inline-size: 0;
		overflow-wrap: anywhere;
	}

	.name {
		font: var(--text-body);
	}

	.detail {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}
</style>
