<script lang="ts">
	/* One kind's things shared with, or restricted for, one User: a page at a time, each named,
	 * opening its own page, with Edit sharing at the end of the row. */
	import { onMount } from 'svelte';
	import { Button, DataRow, DataRows, Pager, Problem } from '$lib/components/common';
	import { counted, filesSaid } from '$lib/entity/entity-counts';
	import { groupsSaid } from '$lib/library/guest-groups';
	import type { ShareTarget, ShareableType } from '$lib/library/sharing';
	import { sayAgo } from '$lib/shell/when';
	import {
		GrantedList,
		grantedHref,
		groupThingName,
		type GrantEffect,
		type GrantedThing
	} from './user-grants.svelte';

	interface Props {
		user: string;
		kind: ShareableType;
		effect: GrantEffect;
		/** How many there are, from the summary. */
		total: number;
		/** The kind's words, one and many, for the pager. */
		noun: [string, string];
		/** Open the sharing panel on one thing. */
		onedit: (target: ShareTarget) => void;
	}

	let { user, kind, effect, total, noun, onedit }: Props = $props();

	// svelte-ignore state_referenced_locally
	const list = new GrantedList(user, kind, effect, () => total, noun);
	onMount(() => void list.read(0));

	/* A thing with no id is in the reading admin's locked Hidden: said by its kind, with no way
	   to it. */
	function labelOf(thing: GrantedThing): string {
		if (thing.id === null) return groupThingName({ kind, name: null });
		return thing.name ?? 'Deleted';
	}

	function keyOf(thing: GrantedThing): string {
		return thing.id ?? `held:${list.things.indexOf(thing)}`;
	}

	/* Whether it was given to them directly, and by which groups. */
	function howSaid(thing: GrantedThing): string[] {
		const names = (thing as Partial<GrantedThing>).through ?? [];
		const through = names.length > 0 ? [`Through ${groupsSaid(names)}`] : [];
		const direct = (thing as Partial<GrantedThing>).direct !== false;
		return direct && through.length > 0 ? ['Directly', ...through] : through;
	}

	/* What they can see of it, when it was decided, and what takes it back. */
	function detailOf(thing: GrantedThing): string {
		const now = Date.now() / 1000;
		if (effect === 'restrict') {
			return [`Restricted ${sayAgo(thing.created_at, now)}`, ...howSaid(thing)].join('. ');
		}
		const parts = [filesSaid(thing.files)];
		if (thing.hidden_files > 0) parts[0] += `, and ${counted(thing.hidden_files)} in their Hidden`;
		parts.push(`Shared ${sayAgo(thing.created_at, now)}`, ...howSaid(thing));
		if (thing.hidden) parts.push('Hidden by this guest');
		if (thing.restricted) parts.push('A restriction hides some or all of these files');
		return parts.join('. ');
	}
</script>

{#if list.failed}
	<Problem
		failure={list.failure}
		message="This list couldn't be loaded. Reload the page to try again."
	/>
{:else if list.loaded}
	<DataRows items={list.things} key={keyOf} label={noun[1]} edges>
		{#snippet row(thing: GrantedThing)}
			{@const href = grantedHref(kind, thing)}
			<DataRow>
				<span class="thing">
					{#if href}<a class="name" {href}>{labelOf(thing)}</a>{:else}<span class="name">
							{labelOf(thing)}
						</span>{/if}
					{#if thing.within}<span class="detail">In {thing.within}</span>{/if}
					{#if thing.id === null}<span class="detail">In your Hidden</span>{/if}
					<span class="detail">{detailOf(thing)}</span>
				</span>
				{#snippet trailing()}
					{@const id = thing.id}
					{#if id !== null}
						<Button
							tone="ghost"
							icon="edit"
							aria-label="Edit sharing for {labelOf(thing)}"
							onclick={() => onedit({ type: kind, id, label: labelOf(thing) })}
						>
							Edit sharing
						</Button>
					{/if}
				{/snippet}
			</DataRow>
		{/snippet}
	</DataRows>
	{#if list.paged}<Pager {...list.pager} />{/if}
{/if}

<style>
	.thing {
		display: flex;
		flex-direction: column;
		min-inline-size: 0;
	}

	.name {
		font: var(--text-body);
		color: var(--sift-ink);
	}

	.detail {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
