<script lang="ts">
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import { untrack } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';

	import { isMissing } from '$lib/api/client';
	import { openAsset } from '$lib/player/asset-view';
	import Button from '$lib/components/common/Button.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import PanelLoading from '$lib/components/organize/PanelLoading.svelte';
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

	const FROM = 'faces';

	const personId = $derived(page.params.person ?? '');
	const pileId = $derived(page.params.pile ?? '');
	const review = $derived(`${personId} ${pileId}`);
	const here = stillHere(() => review);

	let name = $state<string | null>(null);
	let held = $state<Sighting[]>([]);
	const refused = new SvelteSet<string>();
	const faces = $derived(held.filter((one) => !refused.has(one.track_id)));
	let total = $state(0);
	const left = $derived(Math.max(0, total - refused.size));
	let offset = $state(0);
	let loading = $state(true);
	let missing = $state(false);
	let failed = $state(false);
	let busy = $state<string | null>(null);

	const heading = $derived(
		name === null
			? 'Faces that could be one Person'
			: `${left === 1 ? 'One face' : `${counted(left)} faces`} that could be ${name}`
	);

	const who = $derived(name ?? 'them');

	let asks = 0;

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

	reloadOnLibraryChange(() => {
		if (!loading && busy === null) void load();
	});

	async function agree(ids: readonly string[], who: string) {
		if (busy || ids.length === 0) return;
		busy = who;
		const asked = review;
		try {
			const answer = await confirmGroups(personId, [pileId], ids);
			const named =
				answer.changed === 1 ? 'One face is named' : `${counted(answer.changed)} faces are named`;
			decided(named, answer.decision_id ?? null);
			if (here(asked)) await goto(`/organize/${FROM}`);
		} catch {
			toasts.show("Sift couldn't confirm those faces", { tone: 'error' });
		} finally {
			busy = null;
		}
	}

	async function refuse(face: Sighting) {
		if (busy) return;
		busy = face.track_id;
		const asked = review;
		const about = { personId, name };
		try {
			const answer = await rejectFace(face.track_id, about.personId);
			decided(
				[
					"Sift won't suggest that face for ",
					about.name ? thing('person', about.personId, about.name) : 'this Person',
					' again'
				],
				answer.decision_id ?? null,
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

	async function refuseAll() {
		if (busy) return;
		busy = 'page';
		const asked = review;
		try {
			const answer = await rejectGroups(personId, [pileId]);
			decided(
				answer.changed === 1
					? "Sift won't suggest that face for this Person again"
					: `Sift won't suggest those ${counted(answer.changed)} faces for this Person again`,
				answer.decision_id ?? null
			);
			if (here(asked)) await goto(`/organize/${FROM}`);
		} catch {
			toasts.show("Sift couldn't discard those suggestions", { tone: 'error' });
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
		<PanelLoading of="faces" pressed />
	{:else if missing}
		<Empty scope="page" icon="face" title="You already answered this group">
			Someone named, discarded or changed this group after you opened Organize.
			<a href={`/organize/${FROM}`}>Back to Faces</a>
		</Empty>
	{:else if failed}
		<Problem message="Sift couldn't load this page. Try again in a moment." />
	{:else if faces.length === 0}
		<Empty scope="page" icon="face" title="Nothing left to review">
			You reviewed every face in this group.
			<a href={`/organize/${FROM}`}>Back to Faces</a>
		</Empty>
	{:else}
		<ul class="faces" aria-label="Faces in this group">
			{#each faces as face (face.track_id)}
				<li>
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

{#snippet pageAnswers()}
	<Answers
		yes={{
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

	.pair {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-1);
	}
</style>
