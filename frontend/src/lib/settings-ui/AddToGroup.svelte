<script lang="ts">
	/* Settings > Users: the sheet behind Add to group on a guest's row. Every group, ticked where
	 * the guest is in it already; a name nothing has creates that group with the guest in it. */
	import { PickDialog, type Choice } from '$lib/components/common';
	import { counted } from '$lib/entity/entity-counts';
	import { saveProblem } from '$lib/entity/records.svelte';
	import { libraryChanges } from '$lib/library/changes.svelte';
	import {
		GROUP_NAME_MAX,
		addToGroup,
		createGroup,
		fetchGroup,
		fetchGroups,
		groupsSaid,
		takeOutOfGroup
	} from '$lib/library/guest-groups';
	import { toasts } from '$lib/shell/toasts.svelte';

	interface Guest {
		id: string;
		username: string;
	}

	const WORDS = {
		title: (name: string): string => `Add ${name} to a group`,
		help: 'Choose which groups this guest is in. Deselect a group to remove them from it.',
		find: 'Type a group name',
		none: 'No groups yet. Enter a name to create one.',
		notLoaded: "Sift couldn't load the groups. Try again.",
		joined: (name: string, groups: string): string => `${name} was added to ${groups}`,
		left: (name: string, groups: string): string => `${name} was removed from ${groups}`,
		notAdded: "Sift couldn't add that guest to the group",
		notRemoved: "Sift couldn't remove that guest from the group"
	};

	/* The finishing press, for how many groups the guest joins and how many they leave. */
	function finishing(on: number, off: number): string {
		if (on > 0 && off > 0) return 'Save';
		if (off > 0) return off === 1 ? 'Remove from group' : `Remove from ${counted(off)} groups`;
		return on > 1 ? `Add to ${counted(on)} groups` : 'Add to group';
	}

	let open = $state(false);
	let guest = $state<Guest | null>(null);
	let choices = $state<Choice[]>([]);
	/* The groups the guest was in as the sheet opened. */
	let inside: string[] = [];
	/* Which press the answers belong to, so a slow one cannot open the sheet on another guest. */
	let asked = 0;

	/* Read before the sheet opens, because the sheet asks which rows are ticked as it opens. */
	export async function choose(user: Guest) {
		const mine = ++asked;
		try {
			const groups = await fetchGroups();
			const held = await Promise.all(
				groups.filter((one) => one.members > 0).map((one) => fetchGroup(one.id))
			);
			if (mine !== asked) return;
			inside = held
				.filter((one) => one.members.some((member) => member.user_id === user.id))
				.map((one) => one.id);
			choices = groups.map(({ id, name }) => ({ id, name }));
			guest = user;
			open = true;
		} catch (error) {
			if (mine === asked) toasts.show(WORDS.notLoaded, { tone: 'error', failure: error });
		}
	}

	/* One write a group, then what landed is said and every list of the groups reads again. */
	async function write(
		groups: Choice[],
		one: (groupId: string, userId: string) => Promise<unknown>,
		said: (guest: string, groups: string) => string,
		sorry: string
	) {
		if (!guest) return;
		const { id, username } = guest;
		const landed: string[] = [];
		try {
			for (const group of groups) {
				await one(group.id, id);
				landed.push(group.name);
			}
		} catch (error) {
			toasts.show(saveProblem(error, sorry), { tone: 'error', failure: error });
		}
		if (landed.length > 0) toasts.show(said(username, groupsSaid(landed)), { tone: 'success' });
		// Rung after a refusal too: a group created for this guest is there whether they joined it.
		libraryChanges.changed();
	}
</script>

<PickDialog
	bind:open
	title={WORDS.title(guest?.username ?? '')}
	subject={WORDS.help}
	{choices}
	placeholder={WORDS.find}
	none={WORDS.none}
	maxlength={GROUP_NAME_MAX}
	createLabel="Create"
	oncreate={createGroup}
	already={async () => Object.fromEntries(inside.map((id) => [id, 'all' as const]))}
	confirmLabel={finishing}
	onpick={(chosen: Choice[]) =>
		void write(chosen, (group, user) => addToGroup(group, [user]), WORDS.joined, WORDS.notAdded)}
	onunpick={(dropped: Choice[]) =>
		void write(dropped, takeOutOfGroup, WORDS.left, WORDS.notRemoved)}
/>
