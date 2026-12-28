<script lang="ts">
	/* The sharing panel's two lists on a phone, a row a group and a row a guest. The panel holds what
	 * is recorded and what is chosen; under a guest stands only what the lit answer does not say. */
	import type { Snippet } from 'svelte';
	import { Problem, SectionHeading } from '$lib/components/common';
	import SharingRow from '$lib/components/SharingRow.svelte';
	import { guestsSaid, type GuestGroup } from '$lib/library/guest-groups';
	import type { Reading, ShareableUser, SharingReason, Standing } from '$lib/library/sharing';

	interface Props {
		groups: GuestGroup[];
		/** Why the groups could not be read, where they could not. */
		failed: { why: unknown } | null;
		guests: ShareableUser[];
		saving: boolean;
		said: Record<Reading, string>;
		/** What is set on the thing itself, for a group and for a guest. */
		groupReading: (group: GuestGroup) => Reading;
		localReading: (user: ShareableUser) => Reading;
		/** What it comes to for a guest, and why. */
		reading: (user: ShareableUser) => Reading;
		reasons: (user: ShareableUser) => SharingReason[];
		ongroup: (group: GuestGroup, standing: Standing) => void;
		onguest: (user: ShareableUser, standing: Standing) => void;
		whys: Snippet<[Reading, SharingReason[]]>;
		notes: Snippet<[ShareableUser]>;
	}

	let {
		groups,
		failed,
		guests,
		saving,
		said,
		groupReading,
		localReading,
		reading,
		reasons,
		ongroup,
		onguest,
		whys,
		notes
	}: Props = $props();

	const sectioned = $derived(groups.length > 0 || failed !== null);
</script>

{#if sectioned}
	<SectionHeading level={3}>Groups</SectionHeading>
	<ul aria-label="Groups">
		{#each groups as group (group.id)}
			{@const held = groupReading(group)}
			<SharingRow
				name={group.name}
				aside="{guestsSaid(group.members)}{held === 'mixed' ? `, ${said.mixed}` : ''}"
				value={held}
				{saving}
				onchoose={(standing) => ongroup(group, standing)}
			/>
		{/each}
		{#if failed}
			<li><Problem failure={failed.why} message="The groups couldn't be loaded." /></li>
		{/if}
	</ul>
{/if}
{#if guests.length > 0}
	{#if sectioned}<SectionHeading level={3}>Guests</SectionHeading>{/if}
	<ul aria-label="Guests">
		{#each guests as user (user.id)}
			{@const word = reading(user)}
			{@const local = localReading(user)}
			{@const given = reasons(user).filter((one) => !(one.here && one.decides))}
			<SharingRow
				name={user.username}
				aside={word === 'mixed' || word !== local ? said[word] : undefined}
				value={local}
				outcome={word}
				{saving}
				onchoose={(standing) => onguest(user, standing)}
			>
				{#if given.length > 0}
					<div class="under">{@render whys(word, given)}</div>
				{/if}
				{@render notes(user)}
			</SharingRow>
		{/each}
	</ul>
{/if}

<style>
	ul {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		margin: 0 0 var(--space-4);
		padding: 0;
		list-style: none;
	}

	/* A line for each thing that reaches the guest. */
	.under {
		flex: 1 0 100%;
		display: flex;
		flex-direction: column;
		gap: var(--space-half);
	}
</style>
