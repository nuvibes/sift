<script lang="ts">
	/* Settings > Users > Groups of guests: each group with how many guests it holds; a row opens on
	 * who is in it, the guests who could be added, its name and its removal. What a group is shared
	 * is decided on the thing itself, with Share. */
	import { onMount, untrack } from 'svelte';
	import { ApiError } from '$lib/api/client';
	import {
		Button,
		ConfirmDialog,
		DataRow,
		DataRows,
		FormCard,
		Problem,
		SectionHeading,
		ShowMore,
		TextInput
	} from '$lib/components/common';
	import { FirstFewEach } from '$lib/components/common/show-more.svelte';
	import { saveProblem } from '$lib/entity/records.svelte';
	import { libraryChanges, settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import {
		GROUP_NAME_MAX,
		addToGroup,
		createGroup,
		fetchGroup,
		fetchGroupThings,
		fetchGroups,
		guestsSaid,
		membershipSaid,
		removalSaid,
		removeGroup,
		renameGroup,
		takeOutOfGroup,
		withTask,
		type GroupDetail,
		type GuestGroup
	} from '$lib/library/guest-groups';
	import { hasTask } from '$lib/library/sharing';
	import { toasts } from '$lib/shell/toasts.svelte';
	import ActionRow from './ActionRow.svelte';
	import FieldRow from './FieldRow.svelte';
	import GroupThings from './GroupThings.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { grantedHref, groupThingName } from './user-grants.svelte';
	import { GROUPS } from './Users.search';

	interface Guest {
		id: string;
		username: string;
	}

	interface Props {
		/** Every guest, as the pane above lists them: who a group can hold. */
		guests: Guest[];
	}

	let { guests }: Props = $props();

	let groups = $state<GuestGroup[]>([]);
	let failed = $state(false);
	let failure = $state<unknown>(null);
	let open = $state<string | null>(null);
	let detail = $state<GroupDetail | null>(null);
	let busy = $state(false);

	let newName = $state('');
	let newError = $state<string | undefined>(undefined);
	let renameTo = $state('');
	let renameError = $state<string | undefined>(undefined);

	/* What a name was refused for is said about that name: another one typed takes it away. */
	$effect(() => {
		void newName;
		untrack(() => (newError = undefined));
	});
	$effect(() => {
		void renameTo;
		untrack(() => (renameError = undefined));
	});
	let removing = $state(false);
	/* Which guests lose which, under the question; shut again each time it is asked. */
	let showingLost = $state(false);
	$effect(() => {
		if (removing) untrack(() => (showingLost = false));
	});

	/* A new reader with each answer drawn, so a list on screen is read again after a change. */
	const reader = (which: 'things' | 'losing') => {
		const id = detail?.id ?? '';
		return (limit: number, offset: number) => fetchGroupThings(id, which, limit, offset);
	};
	const given = $derived(reader('things'));
	const lost = $derived(reader('losing'));

	const folds = new FirstFewEach();

	const outside = $derived(
		detail === null
			? []
			: guests.filter((guest) => !detail?.members.some((one) => one.user_id === guest.id))
	);

	async function load() {
		try {
			groups = await fetchGroups();
			failed = false;
		} catch (error) {
			[failed, failure] = [true, error];
		}
	}

	/* Draws a group as the server holds it. A new name being typed is kept: only a box still
	   saying the old one follows it. */
	function draw(answer: GroupDetail) {
		if (detail === null || renameTo === detail.name) renameTo = answer.name;
		detail = answer;
	}

	async function read(id: string) {
		try {
			const answer = await fetchGroup(id);
			// Another group may have been opened since.
			if (open !== id) return;
			draw(answer);
		} catch {
			if (open !== id) return;
			detail = null;
			open = null;
		}
	}

	onMount(() => void load());

	/* The bell this list rang itself, which it has already drawn. */
	let rang = -1;
	whenChanged(libraryChanges, () => {
		if (libraryChanges.generation === rang) return;
		void load();
		if (open) void read(open);
	});
	/* A group created or renamed on another tab. */
	whenChanged(settingChanges, () => void load());

	function toggle(group: GuestGroup) {
		renameError = undefined;
		if (open === group.id) {
			open = null;
			detail = null;
			return;
		}
		open = group.id;
		detail = null;
		void read(group.id);
	}

	function taken(error: unknown): string | undefined {
		return error instanceof ApiError && error.status === 409 ? GROUPS.nameTaken : undefined;
	}

	/* Run one write, then draw the list again and tell every screen that sharing moved. */
	async function act(write: () => Promise<GroupDetail | void>, sorry: string) {
		// One write at a time, so two presses cannot race.
		if (busy) return;
		busy = true;
		try {
			const answered = await write();
			if (answered && answered.id === open) draw(answered);
			await load();
			libraryChanges.changed();
			rang = libraryChanges.generation;
		} catch (error) {
			toasts.show(saveProblem(error, sorry), { tone: 'error', failure: error });
		} finally {
			busy = false;
		}
	}

	/** A change of who is in a group that left many files to a task says where the task is. */
	async function followed(
		write: Promise<GroupDetail & { job_id?: string | null }>,
		verb: 'Added' | 'Removed',
		guest: { id: string; username: string },
		group: { id: string; name: string }
	): Promise<GroupDetail> {
		const answered = await write;
		if (hasTask(answered))
			toasts.show(withTask(membershipSaid(verb, guest, group)), { tone: 'success' });
		return answered;
	}

	async function create() {
		const name = newName.trim();
		if (busy) return;
		if (!name) {
			newError = GROUPS.nameNeeded;
			return;
		}
		newError = undefined;
		busy = true;
		try {
			const made = await createGroup(name);
			newName = '';
			await load();
			open = made.id;
			detail = null;
			await read(made.id);
		} catch (error) {
			newError = taken(error) ?? saveProblem(error, GROUPS.notCreated);
		} finally {
			busy = false;
		}
	}

	async function rename() {
		const name = renameTo.trim();
		if (busy || !detail || name === detail.name) return;
		if (!name) {
			renameError = GROUPS.nameNeeded;
			return;
		}
		renameError = undefined;
		busy = true;
		const { id } = detail;
		try {
			const answered = await renameGroup(id, name);
			if (open === id) {
				// Typed on since: that is the next name, not this one.
				if (renameTo.trim() === name) renameTo = answered.name;
				detail = answered;
			}
			await load();
		} catch (error) {
			const why = taken(error) ?? saveProblem(error, GROUPS.notRenamed);
			// Said under the name it is about, or in a toast once that group is shut.
			if (open === id) renameError = why;
			else toasts.show(why, { tone: 'error', failure: error });
		} finally {
			busy = false;
		}
	}

	async function remove() {
		if (!detail) return;
		const gone = detail;
		await act(async () => {
			const answered = await removeGroup(gone.id);
			if (open === gone.id) {
				open = null;
				detail = null;
			}
			const said = GROUPS.removed(gone.name);
			toasts.show(hasTask(answered) ? withTask([{ text: said }]) : said, { tone: 'success' });
		}, "Sift couldn't delete that group");
	}
</script>

<SettingGroup id="users.groups" heading={GROUPS.name} help={GROUPS.help}>
	<FormCard onsubmit={create}>
		<FieldRow label={GROUPS.field} error={newError}>
			{#snippet control({ id, describedBy, invalid })}
				<TextInput
					{id}
					{describedBy}
					{invalid}
					type="text"
					autocomplete="off"
					maxlength={GROUP_NAME_MAX}
					bind:value={newName}
				/>
			{/snippet}
			{#snippet press()}
				<Button type="submit" icon="add">
					{GROUPS.create}
				</Button>
			{/snippet}
		</FieldRow>
	</FormCard>

	{#if failed}
		<Problem {failure} message={GROUPS.notLoaded} />
	{:else if groups.length === 0}
		<p class="note">{GROUPS.none}</p>
	{:else}
		<DataRows items={groups} key={(group: GuestGroup) => group.id} label={GROUPS.name} folds edges>
			{#snippet row(group: GuestGroup)}
				<DataRow
					figure={guestsSaid(group.members)}
					expanded={open === group.id}
					ontoggle={() => toggle(group)}
					toggleLabel={group.name}
				>
					<span class="who">
						<span class="name">{group.name}</span>
						<span class="state">
							{#if group.only?.name || group.only?.kind === 'global'}
								{@const href = grantedHref(group.only.kind, group.only)}
								{group.only.effect === 'share' ? GROUPS.shared : GROUPS.restricted}:
								{#if href}<a {href}>{groupThingName(group.only)}</a>{:else}{groupThingName(
										group.only
									)}{/if}
							{:else}{GROUPS.given(group.things)}{/if}
						</span>
					</span>
					{#snippet expansion()}
						{#if open === group.id && detail}
							{@const inside = folds.of(`in:${group.id}`, () => detail?.members.length ?? 0)}
							{@const others = folds.of(`out:${group.id}`, () => outside.length)}
							<div class="inside">
								{#if detail.things > 0}
									<SectionHeading level={3}>{GROUPS.things}</SectionHeading>
									<GroupThings read={given} label={GROUPS.things} />
								{/if}

								<SectionHeading level={3}>{GROUPS.inIt}</SectionHeading>
								{#if detail.members.length === 0}
									<p class="note">{GROUPS.empty}</p>
								{:else}
									<DataRows
										items={detail.members.slice(0, inside.shown)}
										key={(one: { user_id: string }) => one.user_id}
										label={GROUPS.inIt}
										edges
									>
										{#snippet row(one: { user_id: string; username: string })}
											<DataRow compact>
												<span class="name">{one.username}</span>
												{#snippet trailing()}
													<Button
														tone="ghost"
														aria-label="Remove {one.username} from {group.name}"
														onclick={() =>
															void act(
																() =>
																	followed(
																		takeOutOfGroup(group.id, one.user_id),
																		'Removed',
																		{ id: one.user_id, username: one.username },
																		group
																	),
																"Sift couldn't remove that guest from the group"
															)}
													>
														{GROUPS.takeOut}
													</Button>
												{/snippet}
											</DataRow>
										{/snippet}
									</DataRows>
									<ShowMore of={inside} noun="guests" />
								{/if}

								<SectionHeading level={3}>{GROUPS.add}</SectionHeading>
								{#if outside.length === 0}
									<p class="note">{guests.length === 0 ? GROUPS.noGuests : GROUPS.everyone}</p>
								{:else}
									<DataRows
										items={outside.slice(0, others.shown)}
										key={(one: Guest) => one.id}
										label={GROUPS.add}
										edges
									>
										{#snippet row(one: Guest)}
											<DataRow compact>
												<span class="name">{one.username}</span>
												{#snippet trailing()}
													<Button
														tone="ghost"
														icon="add"
														aria-label="Add {one.username} to {group.name}"
														onclick={() =>
															void act(
																() => followed(addToGroup(group.id, [one.id]), 'Added', one, group),
																"Sift couldn't add that guest to the group"
															)}
													>
														{GROUPS.addOne}
													</Button>
												{/snippet}
											</DataRow>
										{/snippet}
									</DataRows>
									<ShowMore of={others} noun="guests" />
								{/if}

								<FormCard onsubmit={rename}>
									<FieldRow label={GROUPS.field} error={renameError}>
										{#snippet control({ id, describedBy, invalid })}
											<TextInput
												{id}
												{describedBy}
												{invalid}
												type="text"
												autocomplete="off"
												maxlength={GROUP_NAME_MAX}
												bind:value={renameTo}
											/>
										{/snippet}
										{#snippet press()}
											<Button type="submit" icon="edit_square">
												{GROUPS.rename}
											</Button>
										{/snippet}
									</FieldRow>
								</FormCard>
								<ActionRow
									label={GROUPS.removeName}
									help={GROUPS.removeHelp}
									action={GROUPS.remove}
									destructive
									onclick={() => (removing = true)}
								/>
							</div>
						{/if}
					{/snippet}
				</DataRow>
			{/snippet}
		</DataRows>
	{/if}
</SettingGroup>

{#if detail}
	<ConfirmDialog
		bind:open={removing}
		title="Delete {detail.name}?"
		consequence={removalSaid(detail)}
		confirmLabel={GROUPS.remove}
		destructive
		onconfirm={() => void remove()}
	>
		{#snippet extra()}
			{#if detail && detail.losing_guests > 0}
				<div class="lost">
					<Button
						tone="link"
						aria-expanded={showingLost}
						onclick={() => (showingLost = !showingLost)}
					>
						{GROUPS.showWhich}
					</Button>
					{#if showingLost}<GroupThings read={lost} label={GROUPS.losing} />{/if}
				</div>
			{/if}
		{/snippet}
	</ConfirmDialog>
{/if}

<style>
	.note {
		margin: var(--space-2) 0 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.who {
		display: flex;
		flex-direction: column;
		min-inline-size: 0;
	}

	.name {
		font: var(--text-body);
		color: var(--sift-ink);
	}

	.state {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	/* Clear of the question above it and the buttons below. */
	.lost {
		margin-block: var(--space-2);
	}

	/* What a group's row opens on, under the row. */
	/* The list stands on the pane's edges, past its sides: what a row opens on comes back in to
	   them. */
	.inside {
		margin-block-start: var(--space-2);
		padding-inline-start: var(--space-2);
		padding-inline-end: var(--space-3);
		white-space: normal;
	}
</style>
