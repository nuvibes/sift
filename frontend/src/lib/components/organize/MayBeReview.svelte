<script lang="ts">
	/*
	 * One unnamed group that may be somebody, face by face: the review a "these groups may be her"
	 * card opens, the same way a person's card opens her suggested faces.
	 *
	 * The card asks about whole groups; this page asks about each face in one of them, which is
	 * what somebody does when the group is close but not certainly her. Every face has its own Yes
	 * and No, and the page has one answer for everything on it.
	 *
	 * The answers are the card's own doors, so nothing here is a second way to say the same thing:
	 *
	 *   Yes on a face, or on the page:  `confirmGroups` with those faces. They are confirmed (they
	 *                                   are the ones somebody looked at) and the rest of the group
	 *                                   is offered as questions about her, which is where the review
	 *                                   carries on: her own Needs your input.
	 *   No on a face:                   `rejectFace`. That face is not her, remembered, and it stays
	 *                                   in its group for somebody to name.
	 *   No, none of this group:         `refuseGroups`, the card's own No for this one group.
	 *
	 * The faces are the group's own page (`faceGroup`) asked about this person, which leaves out and
	 * does not count the faces already refused as them. The person is read by id, so the page needs
	 * nothing the card has not already got.
	 */
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import { untrack } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';

	import { isMissing } from '$lib/api/client';
	import { openAsset } from '$lib/player/asset-view';
	import { Button, Empty, Pressable, Problem, Skeleton, Tooltip } from '$lib/components/common';
	import Pager from '$lib/components/common/Pager.svelte';
	import Answers from '$lib/components/organize/Answers.svelte';
	import OrganizeHeader from '$lib/components/organize/OrganizeHeader.svelte';
	import NearCrop from '$lib/components/faces/NearCrop.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import {
		FACES_PER_PAGE,
		confirmGroups,
		faceGroup,
		rejectFace,
		rejectGroups,
		type Sighting
	} from '$lib/people/faces.svelte';
	import { organizeCrumbs } from '$lib/organize/bands';
	import { decided, heldBoard } from '$lib/organize/organize.svelte';
	import { people } from '$lib/people/people.svelte';
	import { stillHere } from '$lib/shell/still-here';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import { momentary } from '$lib/tips/greyed';

	/** The tab the card is on, which this page belongs to for its trail. */
	const FROM = 'faces';

	const personId = $derived(page.params.person ?? '');
	const pileId = $derived(page.params.pile ?? '');
	const review = $derived(`${personId} ${pileId}`);
	const here = stillHere(() => review);

	let name = $state<string | null>(null);
	let held = $state<Sighting[]>([]);
	/** The faces answered No here since the read on screen was asked for, so still in its count. */
	const refused = new SvelteSet<string>();
	const faces = $derived(held.filter((one) => !refused.has(one.track_id)));
	/** The faces left to answer, which the pages are counted over. */
	let total = $state(0);
	const left = $derived(Math.max(0, total - refused.size));
	let offset = $state(0);
	let loading = $state(true);
	let missing = $state(false);
	let failed = $state(false);
	/** The face being answered, or `page` for the page's own answer. One at a time. */
	let busy = $state<string | null>(null);

	/* What the page is about, in the card's own words: a count of faces and who they may be. */
	const heading = $derived(
		name === null
			? 'Faces that may be one person'
			: `${left === 1 ? 'One face' : `${counted(left)} faces`} that may be ${name}`
	);

	/* Who each face's answer names: the person, or "them" until the name has been read. One value,
	   so each answer is one label that starts with its Yes or No. */
	const who = $derived(name ?? 'them');

	/* Where the rest of the review goes once a Yes has offered the others to her. */
	const herReview = $derived(
		`/organize/known-people/${encodeURIComponent(personId)}?show=suggested&via=${FROM}`
	);

	/* The newest read is the only one drawn. One asked for before a No would bring that face back. */
	let asks = 0;

	/* Read the page. A read in place (`loading` false) keeps the faces drawn when it fails; one that
	   overtakes a first read answers for it. */
	async function load() {
		const ask = ++asks;
		const answered = [...refused];
		try {
			const [person, group] = await Promise.all([
				people.one(personId).catch(() => null),
				faceGroup(pileId, { limit: FACES_PER_PAGE, offset }, personId)
			]);
			if (ask !== asks) return;
			if (person && person.name !== name) name = person.name;
			if (JSON.stringify(group.group.faces) !== JSON.stringify(held)) held = group.group.faces;
			total = group.total;
			for (const id of answered) refused.delete(id);
			missing = failed = false;
			loading = held.length === 0 && total > 0 && offset > 0;
			/* The last page's faces are all answered: back to the first, where some are left. */
			if (loading) offset = 0;
		} catch (error) {
			if (ask !== asks) return;
			if (loading || isMissing(error)) {
				missing = isMissing(error);
				failed = !missing;
				held = [];
				total = 0;
			}
			loading = false;
		}
	}

	/* Another group, or another person: nothing answered about the last one holds. */
	$effect(() => {
		void personId;
		void pileId;
		untrack(() => {
			refused.clear();
			name = null;
			held = [];
			total = 0;
			offset = 0;
		});
	});
	$effect(() => {
		void personId;
		void pileId;
		void offset;
		untrack(() => {
			loading = true;
			void load();
		});
	});

	/* A change elsewhere (a rename, a face decided on another screen) re-reads in place; a pile gone
	   since says so, and a failed re-read leaves the faces drawn. Not while an answer is on its way. */
	reloadOnLibraryChange(() => {
		if (!loading && busy === null) void load();
	});

	/* A Yes on some of the faces: those are confirmed, and the rest of the group becomes questions
	   about her, so the review carries on in her own list when anything was offered. */
	async function agree(ids: readonly string[], who: string) {
		if (busy || ids.length === 0) return;
		busy = who;
		const asked = review;
		try {
			const answer = await confirmGroups(personId, [pileId], ids);
			const named =
				answer.changed === 1 ? 'One face is named' : `${counted(answer.changed)} faces are named`;
			const more =
				answer.offered > 0 ? `. ${counted(answer.offered)} more are waiting for your answer` : '';
			decided(`${named}${more}`, answer.decision_id ?? null);
			if (here(asked)) await goto(answer.offered > 0 ? herReview : `/organize/${FROM}`);
		} catch {
			toasts.show("Those faces couldn't be confirmed", { tone: 'error' });
		} finally {
			busy = null;
		}
	}

	/* No on one face: that face is not her. It leaves this page and stays in its group, and the page
	   is read again so the faces after it close up and the next page starts where this one ends. */
	async function refuse(face: Sighting) {
		if (busy) return;
		busy = face.track_id;
		const asked = review;
		const about = { personId, name };
		try {
			const answer = await rejectFace(face.track_id, about.personId);
			decided(
				[
					"That face won't be suggested for ",
					about.name ? thing('person', about.personId, about.name) : 'this person',
					' again'
				],
				answer.decision_id ?? null,
				/* Read again rather than put back here: the server says where the face stands. */
				{ after: () => (here.about(asked) ? load() : undefined) }
			);
			if (!here.about(asked)) return;
			refused.add(face.track_id);
			if (faces.length === 0 && left > 0) loading = true;
			if (left > 0) void load();
		} catch {
			toasts.show("Sift couldn't save that answer", { tone: 'error' });
		} finally {
			busy = null;
		}
	}

	/* No for the whole group: the card's own No, about this group alone. */
	async function refuseAll() {
		if (busy) return;
		busy = 'page';
		const asked = review;
		try {
			const answer = await rejectGroups(personId, [pileId]);
			decided(
				answer.changed === 1
					? "That face won't be suggested for this person again"
					: `${counted(answer.changed)} faces won't be suggested for this person again`,
				answer.decision_id ?? null
			);
			if (here(asked)) await goto(`/organize/${FROM}`);
		} catch {
			toasts.show("Those suggestions couldn't be discarded", { tone: 'error' });
		} finally {
			busy = null;
		}
	}

	const onPage = $derived(faces.map((face) => face.track_id));
</script>

<svelte:head><title>Faces that may be one person</title></svelte:head>

<PageFrame
	crumbs={organizeCrumbs(heldBoard.found?.queues ?? [], FROM, heading, undefined, FROM)}
	footer={total > FACES_PER_PAGE ? pagerFooter : undefined}
>
	{#snippet header()}
		<OrganizeHeader
			queue={FROM}
			here={heading}
			controls={faces.length > 0 ? pageAnswers : undefined}
		></OrganizeHeader>
	{/snippet}

	{#if loading && faces.length === 0}
		<Skeleton lines={3} />
	{:else if missing}
		<Empty scope="page" icon="face" title="This group has been answered">
			This group was named, discarded or regrouped after you opened Organize.
			<a href={`/organize/${FROM}`}>Back to Faces</a>
		</Empty>
	{:else if failed}
		<Problem message="Sift couldn't load this page. Try again in a moment." />
	{:else if faces.length === 0}
		<Empty scope="page" icon="face" title="Nothing left to review">
			Every face in this group has been answered.
			<a href={`/organize/${FROM}`}>Back to Faces</a>
		</Empty>
	{:else}
		<ul class="faces" aria-label="Faces in this group">
			{#each faces as face (face.track_id)}
				<li>
					<!-- The crop opens the file at the moment the face was found, which is usually the
					     only way to tell. -->
					<Pressable
						class="face"
						feedback="none"
						radius="md"
						aria-label="Open the file where this face was found"
						onclick={() => openAsset(face.asset_id, [], face.picture_ms)}
					>
						<NearCrop {face} />
					</Pressable>
					<span class="pair">
						<Tooltip label={`Not ${who}`}>
							<Button
								tone="ghost"
								icon="close"
								aria-label={`No, this face isn't ${who}`}
								busy={busy === face.track_id}
								disabled={momentary(busy !== null)}
								onclick={() => void refuse(face)}
							/>
						</Tooltip>
						<Tooltip label={`This is ${who}`}>
							<Button
								tone="secondary"
								icon="check"
								aria-label={`Yes, this face is ${who}`}
								busy={busy === face.track_id}
								disabled={momentary(busy !== null)}
								onclick={() => void agree([face.track_id], face.track_id)}
							/>
						</Tooltip>
					</span>
				</li>
			{/each}
		</ul>
	{/if}
</PageFrame>

<!-- The page's own answer, at the end of the title's line: Yes for every face on this page, and
     behind the chevron the No for the whole group. -->
{#snippet pageAnswers()}
	<Answers
		yes={{
			// "all" only when the page holds the whole group; a page of a larger group says how many it holds.
			label:
				onPage.length === 1
					? 'Yes, this face'
					: onPage.length < left
						? `Yes, these ${counted(onPage.length)}`
						: `Yes, all ${counted(onPage.length)}`,
			icon: 'check',
			run: () => void agree(onPage, 'page')
		}}
		rest={[{ label: 'No, none of this group', icon: 'close', run: () => void refuseAll() }]}
		about={name ?? 'this group'}
		busy={busy === 'page'}
		disabled={momentary(busy !== null)}
	/>
{/snippet}

{#snippet pagerFooter()}
	<Pager
		{offset}
		shown={held.length}
		{total}
		noun="faces"
		onfirst={() => (offset = 0)}
		onprevious={() => (offset = Math.max(0, offset - FACES_PER_PAGE))}
		onnext={() => (offset = Math.min(offset + FACES_PER_PAGE, Math.max(0, total - 1)))}
		onlast={() => (offset = Math.max(0, Math.floor((total - 1) / FACES_PER_PAGE) * FACES_PER_PAGE))}
		onjump={(position) =>
			(offset = Math.floor(Math.max(0, position - 1) / FACES_PER_PAGE) * FACES_PER_PAGE)}
	/>
{/snippet}

<style>
	.faces {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(7rem, 1fr));
		gap: var(--space-2);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.faces li {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	/* The crop, square, filling its column. `:global` because the class is handed to `Pressable`. */
	.faces :global(.face) {
		display: block;
		inline-size: 100%;
	}

	.faces :global(.face img) {
		display: block;
		inline-size: 100%;
		aspect-ratio: 1;
		border-radius: var(--radius-sm);
		object-fit: cover;
	}

	/* The face's own No and Yes, under it, the Yes on the right. */
	.pair {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-1);
	}
</style>
