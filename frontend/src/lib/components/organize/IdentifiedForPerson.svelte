<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import { isMissing } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import { openAsset } from '$lib/player/asset-view';
	import { page } from '$app/state';
	import Icon from '$lib/components/Icon.svelte';
	import NearCrop from '$lib/components/faces/NearCrop.svelte';
	import Pager from '$lib/components/common/Pager.svelte';
	import { onDestroy, untrack } from 'svelte';

	import { page as address } from '$app/state';
	import { anchorIn, rememberAnchor } from '$lib/grid/anchor';
	import { CardPaging } from '$lib/grid/cards.svelte';
	import OrganizeHeader from '$lib/components/organize/OrganizeHeader.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import { organizeCrumbs, tabOpenedFrom } from '$lib/organize/bands';
	import { decided, heldBoard } from '$lib/organize/organize.svelte';
	import ActionBar from '$lib/components/common/ActionBar.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import ContextMenu from '$lib/components/common/ContextMenu.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import FaceMark from '$lib/components/common/FaceMark.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import SplitButton from '$lib/components/common/SplitButton.svelte';
	import VerbButtons from '$lib/components/common/VerbButtons.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import VerbMore from '$lib/components/common/VerbMore.svelte';
	import { Selection } from '$lib/components/common/selection.svelte';
	import { TileGesture, TILE_ID } from '$lib/components/common/tile-gesture.svelte';
	import PanelLoading from '$lib/components/organize/PanelLoading.svelte';
	import type { TabLink } from '$lib/components/common/Tabs.svelte';
	import { faceVerbs } from '$lib/components/faces/verbs';
	import { deleteFacesAsks } from '$lib/components/faces/group-questions';
	import { barShape, type Verb } from '$lib/components/common/verbs';
	import MoveFacesDialog from '$lib/components/faces/MoveFacesDialog.svelte';
	import { announceSkipped, type BulkWriteDone } from '$lib/library/bulk';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import {
		agreedWith,
		agreeingWith,
		markedAsNot,
		rematching,
		FACE_AGREE,
		FACE_REFUSE,
		markingAsNot,
		untilTasksEnd
	} from '$lib/components/faces/WaitingForYou.svelte';
	import {
		IDENTIFIED_PER_PAGE,
		NAMED,
		acceptFaces,
		confirmLookAlikes,
		formatRange,
		identifiedForPerson,
		moveFaces,
		rejectFace,
		rejectLookAlikes,
		rejectNamed,
		removeFaces,
		setAsideFaces,
		type RunWrite,
		type Sighting
	} from '$lib/people/faces.svelte';
	import { SEE_WHICH } from '$lib/people/off-files';
	import { GREYED } from '$lib/tips/greyed';

	const personId = $derived(page.params.id ?? '');

	let faces = $state<Sighting[]>([]);

	const SHOWN = [
		{
			key: 'suggested',
			title: 'Needs your input',
			blurb: "Sift isn't sure about these faces. Confirm the correct ones."
		},
		{
			key: 'named',
			title: 'Recognized',
			blurb: 'Faces recognized as this Person appear here.'
		}
	] as const;

	type Shown = (typeof SHOWN)[number]['key'];

	let counts = $state<Record<Shown, number> | null>(null);
	let total = $state(0);

	const asked = $derived.by(() => {
		const word = page.url.searchParams.get('show');
		if (word === 'matched' || word === 'confirmed') return 'named';
		return SHOWN.find((one) => one.key === word)?.key;
	});
	const show = $derived<Shown>(
		asked ??
			(counts === null
				? 'suggested'
				: ((SHOWN.find((one) => (counts as Record<Shown, number>)[one.key] > 0)?.key ??
						'suggested') as Shown))
	);
	const showing = $derived(SHOWN.find((one) => one.key === show) ?? SHOWN[0]);
	let loading = $state(true);
	let missing = $state(false);
	let failed = $state(false);
	const paging = new CardPaging(IDENTIFIED_PER_PAGE, 'organize.person-faces');
	let busy = $state(false);
	let confirmRemove = $state(false);
	let confirmAside = $state(false);
	let moving = $state(false);
	let confirmUndo = $state(false);

	const selection = new Selection();
	const gesture = new TileGesture(selection, () => faces.map((face) => face.track_id));
	const picked = $derived(selection.ordered(faces.map((face) => face.track_id)));

	let aimed = $state<string | null>(null);
	const aiming = $derived(aimed ? [aimed] : picked);
	let acting = $state<string[]>([]);

	const opened = $derived(
		tabOpenedFrom(
			heldBoard.found?.queues ?? [],
			'known-people',
			address.url.searchParams.get('via')
		) ?? 'known-people'
	);

	let personName = $state<string | null>(null);

	const proposalsIn = (ids: readonly string[]) =>
		faces.filter(
			(face) => ids.includes(face.track_id) && face.person_id && face.attribution === 'suggested'
		);

	const namedIn = (ids: readonly string[]) =>
		faces.filter((face) => ids.includes(face.track_id) && face.person_id);

	const agreeable = $derived(proposalsIn(aiming));
	const undoable = $derived(namedIn(aiming));
	const clearing = $derived(namedIn(acting));

	const verbs = $derived(
		faceVerbs({
			agree: show === 'suggested' ? (ids) => ((acting = ids), void agree()) : undefined,
			undo: (ids) => ((acting = ids), (confirmUndo = true)),
			move: (ids) => ((acting = ids), (moving = true)),
			setAside: (ids) => ((acting = ids), (confirmAside = true)),
			remove: (ids) => ((acting = ids), (confirmRemove = true))
		}).map((verb) => ({
			...verb,
			primary: verb.primary || (show === 'named' && verb.id === 'undo'),
			disabled:
				busy ||
				(verb.id === 'agree' && agreeable.length === 0) ||
				(verb.id === 'undo' && undoable.length === 0)
		}))
	);
	const shape = $derived(barShape(verbs));

	function aimAt(trackId: string) {
		aimed = selection.has(trackId) ? null : trackId;
	}

	const path = address.url.pathname;
	let arriving = true;

	function settle(at: number, first: string | null | undefined) {
		paging.land(at);
		rememberAnchor(address.url, path, first, at);
	}

	async function load() {
		if (!personId) return;
		failed = false;
		let overtaken = false;
		try {
			const id = personId;
			const tab = show;
			const page = await paging.fill(
				`${id}\n${tab}`,
				() => faces,
				(query) => {
					loading = true;
					return identifiedForPerson(id, query, tab === 'named' ? NAMED : [tab]);
				},
				(answer) => ({ rows: answer.items, total: answer.total, offset: answer.offset })
			);
			if (page === null) {
				overtaken = true;
				return;
			}
			faces = page.rows;
			total = page.total;
			const answer = page.answer;
			if (answer) {
				personName = answer.person_name ?? null;
				counts = {
					suggested: answer.waiting,
					named: answer.confirmed + answer.matched
				};
			}
			missing = false;
			settle(page.offset, faces[0]?.track_id);
		} catch (error) {
			missing = isMissing(error);
			failed = !missing;
			faces = [];
			total = 0;
		} finally {
			if (!overtaken) loading = false;
		}
	}

	let shownLast = untrack(() => show);

	$effect(() => {
		void personId;
		void show;
		void paging.offset;
		void paging.size;
		if (show !== shownLast) {
			shownLast = show;
			paging.forget();
			if (paging.offset !== 0) {
				paging.offset = 0;
				return;
			}
		}
		if (arriving) {
			arriving = false;
			paging.arrive(untrack(() => anchorIn(address.url)));
		}
		untrack(() => void load());
	});

	async function agree() {
		const agreeing = proposalsIn(acting);
		if (agreeing.length === 0) return;
		busy = true;
		try {
			const answer = await acceptFaces(agreeing.map((face) => face.track_id));
			selection.clear();
			toasts.show(
				answer.changed === 1
					? 'That face is confirmed'
					: `${counted(answer.changed)} faces are confirmed`,
				{ tone: 'success' }
			);
			announceSkipped(answer, 'face');
			await load();
		} catch {
			toasts.show("Sift couldn't confirm those faces", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

	async function afterDeciding(message: string, done: BulkWriteDone) {
		selection.clear();
		toasts.show(message, { tone: 'success' });
		announceSkipped(done, 'face');
		await load();
	}

	async function remove() {
		if (acting.length === 0) return;
		busy = true;
		try {
			const done = await removeFaces(acting);
			await afterDeciding(
				done.changed === 1
					? 'That face has been deleted'
					: `${counted(done.changed)} faces have been deleted`,
				done
			);
		} catch {
			toasts.show("Sift couldn't delete those faces", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

	async function setAside() {
		if (acting.length === 0) return;
		busy = true;
		try {
			const done = await setAsideFaces(acting);
			await afterDeciding(
				acting.length === 1
					? 'That face has been discarded'
					: `${counted(acting.length)} faces have been discarded`,
				done
			);
		} catch {
			toasts.show("Sift couldn't discard those faces", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

	async function move(target: string | null) {
		if (acting.length === 0) return;
		busy = true;
		try {
			const done = await moveFaces(acting, target);
			await afterDeciding(
				target === null
					? `${done.changed === 1 ? 'That face is' : `${counted(done.changed)} faces are`} in a new group now`
					: `${done.changed === 1 ? 'That face has' : `${counted(done.changed)} faces have`} joined the other group`,
				done
			);
		} catch {
			toasts.show("Sift couldn't move those faces", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

	async function undo() {
		const undoing = namedIn(acting);
		if (undoing.length === 0) return;
		busy = true;
		try {
			const receipts: string[] = [];
			for (const face of undoing) {
				const answer = await rejectFace(face.track_id, face.person_id as string);
				if (answer.decision_id) receipts.push(answer.decision_id);
			}
			selection.clear();
			const several = [`${counted(undoing.length)} names cleared`, ...SEE_WHICH];
			decided(undoing.length === 1 ? 'Name cleared' : several, receipts, {
				after: load,
				back: (count) => [
					count === 1 ? '1 name is back on ' : `${counted(count)} names are back on `,
					thing('person', personId, personName ?? 'this Person')
				]
			});
			await load();
		} catch {
			toasts.show("Sift couldn't clear those names", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

	let bulking = $state(false);

	const onThisTab = $derived(counts?.[show] ?? 0);
	const onPage = $derived(faces.map((face) => face.track_id));

	type RunScope = components['schemas']['RunScope'];

	let pendingNo = $state<{ scope: RunScope; ids: string[]; count: number } | null>(null);
	let confirmBulkNo = $state(false);

	function scoped(scope: RunScope): { ids: string[]; count: number } {
		if (scope === 'all') return { ids: [], count: onThisTab };
		const ids = scope === 'picked' ? picked : onPage;
		return { ids: [...ids], count: ids.length };
	}

	async function run(yes: boolean, body: RunWrite) {
		if (yes) {
			const agreed = await confirmLookAlikes(personId, body);
			return {
				...agreed,
				said: agreed.running
					? agreeingWith(agreed.changed)
					: agreedWith(agreed, personId, personName)
			};
		}
		const refused =
			show === 'named' ? await rejectNamed(personId, body) : await rejectLookAlikes(personId, body);
		const saying = refused.running ? markingAsNot : markedAsNot;
		return { ...refused, said: saying(refused.changed, personId, personName) };
	}

	let live = true;
	onDestroy(() => (live = false));
	async function follow(task: string): Promise<void> {
		await untilTasksEnd([task], async () => {
			if (live) await load();
			return live;
		});
	}

	async function answer(yes: boolean, scope: RunScope, ids: readonly string[]) {
		if (bulking) return;
		if (scope !== 'all' && ids.length === 0) return;
		bulking = true;
		try {
			const done = await run(yes, scope === 'all' ? { scope } : { scope, track_ids: [...ids] });
			selection.clear();
			if (yes && done.changed > 0) rematching.after(personId);
			if (done.running) {
				toasts.show(done.said, { tone: 'success' });
				await follow(yes ? FACE_AGREE : FACE_REFUSE);
				return;
			}
			decided(done.said, done.decision_id, { after: load });
			await load();
		} catch {
			toasts.show(yes ? "Sift couldn't confirm those faces" : "Sift couldn't clear those names", {
				tone: 'error'
			});
		} finally {
			bulking = false;
		}
	}

	function press(yes: boolean, scope: RunScope) {
		const { ids, count } = scoped(scope);
		if (yes) void answer(true, scope, ids);
		else {
			pendingNo = { scope, ids, count };
			confirmBulkNo = true;
		}
	}

	const leadScope = $derived<RunScope>(picked.length > 0 ? 'picked' : 'page');
	const leadCount = $derived(picked.length > 0 ? picked.length : onPage.length);

	const tabRows = $derived<Verb[]>(
		[
			{ yes: true, id: 'yes', label: 'Yes', icon: 'check' as const },
			{ yes: false, id: 'no', label: 'No', icon: 'close' as const }
		].map((answerRow) => ({
			id: answerRow.id,
			label: answerRow.label,
			icon: answerRow.icon,
			children: [
				{
					id: `${answerRow.id}-page`,
					label:
						onPage.length === 1
							? 'The one face on this page'
							: `All ${onPage.length.toLocaleString()} on this page`,
					icon: 'checklist' as const,
					disabled: bulking || onPage.length === 0,
					run: () => press(answerRow.yes, 'page')
				},
				{
					id: `${answerRow.id}-picked`,
					label:
						picked.length === 0
							? 'Nothing is selected'
							: picked.length === 1
								? 'The one selected'
								: `The ${picked.length.toLocaleString()} selected`,
					icon: 'check_box' as const,
					disabled: bulking || picked.length === 0,
					run: () => press(answerRow.yes, 'picked')
				},
				{
					id: `${answerRow.id}-all`,
					label:
						onThisTab === 1
							? 'The one face in this tab'
							: `All ${onThisTab.toLocaleString()} in this tab`,
					icon: 'groups' as const,
					disabled: bulking || onThisTab === 0,
					run: () => press(answerRow.yes, 'all')
				}
			]
		}))
	);

	const noRows = $derived(tabRows.find((row) => row.id === 'no')?.children ?? []);

	function pressed(face: Sighting, event: MouseEvent) {
		if (gesture.handled(face.track_id, event)) return;
		openAsset(face.asset_id, [], face.picture_ms);
	}

	const first = $derived((personName ?? '').trim().split(/\s+/)[0] || 'them');

	function describe(face: Sighting): string {
		return face.attribution === 'suggested' ? 'Needs your input' : namedHow(face);
	}

	function namedHow(face: Sighting): string {
		if (face.named_by === 'person') return 'Named by hand';
		if (face.confidence == null) return 'Recognized by Sift';
		return `Recognized by Sift, ${Math.round(face.confidence * 100)}% sure`;
	}

	const learnsFrom = $derived(`Sift uses this face to recognize ${first}`);

	const sweepable = (trackId: string) => ({ [TILE_ID]: trackId });

	const tabs = $derived<TabLink[]>(
		SHOWN.map((one) => ({
			id: one.key,
			label: one.title,
			href: `${path}?show=${one.key}`,
			count: counts?.[one.key]
		}))
	);
</script>

<svelte:head><title>Identified</title></svelte:head>

<PageFrame
	crumbs={organizeCrumbs(
		heldBoard.found?.queues ?? [],
		'known-people',
		personName ?? 'Identified faces',
		undefined,
		opened
	)}
>
	{#snippet header()}
		<OrganizeHeader
			queue={opened}
			here={personName ?? 'Identified faces'}
			title={personName ?? 'Identified faces'}
			icon="person"
			showTitle
			{tabs}
			current={show}
			controls={!missing && !failed && onThisTab > 0
				? show === 'named'
					? tabNo
					: tabAnswers
				: undefined}
		></OrganizeHeader>
	{/snippet}
	{#snippet footer()}
		<Pager {...paging.asPager(faces.length, total, 'appearances')} />
	{/snippet}

	{#if loading && faces.length === 0 && total === 0}
		<PanelLoading of="faces" />
	{:else if missing}
		<Empty scope="page" icon="person" title="These faces changed">
			Someone renamed these faces or undid a decision after you opened this page.
		</Empty>
	{:else if failed}
		<Problem message="Sift couldn't load those faces. Try again in a moment." />
	{:else if total === 0}
		<Empty scope="page" icon="person" title={show === 'suggested' ? 'Up to date' : 'No faces yet'}>
			{show === 'suggested'
				? "There aren't any faces that need your input. If Sift isn't sure about a face, it appears here."
				: showing.blurb}
		</Empty>
	{:else}
		<ul class="faces" {@attach paging.cards}>
			{#each faces as face (face.track_id)}
				<li>
					<ContextMenu
						label={`Actions for ${describe(face)}`}
						onOpenChange={(isOpen) => {
							if (!isOpen && aimed === face.track_id) aimed = null;
						}}
					>
						<Pressable
							class="face {face.attribution === 'suggested' ? 'waiting' : ''}"
							feedback="none"
							radius="md"
							picked={selection.has(face.track_id) || aimed === face.track_id}
							oncontextmenu={() => aimAt(face.track_id)}
							onpointerdown={(event) => gesture.pressStart(face.track_id, event)}
							onpointerup={() => gesture.pressEnd()}
							onpointercancel={() => gesture.pressEnd()}
							onclick={(event) => pressed(face, event)}
							aria-label={`${describe(face)}, found at ${formatRange(
								face.started_ms,
								face.ended_ms
							)}${face.is_reference ? `, ${learnsFrom}` : ''}`}
							{...sweepable(face.track_id)}
						>
							<NearCrop {face} />
							{#if face.attribution === 'suggested'}
								<span class="foot">
									<span class="marks"><FaceMark decorative /></span>
									<span class="when">{formatRange(face.started_ms, face.ended_ms)}</span>
								</span>
							{:else}
								<span class="told">
									<Hint
										heading={namedHow(face)}
										sentence={face.is_reference ? `${learnsFrom}.` : ''}
										placement="bottom"
										stretch
									>
										<span class="when">{formatRange(face.started_ms, face.ended_ms)}</span>
									</Hint>
								</span>
							{/if}
							{#if selection.has(face.track_id)}
								<span class="selected-check" aria-hidden="true">
									<Icon name="check" size={16} />
								</span>
							{/if}
						</Pressable>

						{#snippet items()}
							<VerbMenuItems ids={aiming} {verbs} />
						{/snippet}
					</ContextMenu>
				</li>
			{/each}
		</ul>
	{/if}
</PageFrame>

<ActionBar count={picked.length} noun="face" onclear={() => selection.clear()}>
	{#snippet actions()}
		<div class="row"><VerbButtons verbs={shape.named} ids={picked} /></div>
	{/snippet}
	{#snippet overflow()}
		<VerbMore verbs={shape.rest} ids={picked} noun="face" />
	{/snippet}
</ActionBar>

<ConfirmDialog
	bind:open={confirmUndo}
	title={clearing.length === 1 ? 'Clear this name?' : `Clear ${clearing.length} names?`}
	consequence={`Sift won't suggest ${personName || 'that Person'} for ${clearing.length === 1 ? 'this face' : 'these faces'} again. ` +
		"This doesn't change your files."}
	confirmLabel={personName ? `Clear the name ${personName}` : 'Clear the name'}
	destructive={false}
	onconfirm={() => void undo()}
/>

<ConfirmDialog
	bind:open={confirmAside}
	title="Discard these faces?"
	consequence={"This clears the name from these faces and moves them to Discarded groups, where you can restore them. This doesn't " +
		'change your files.'}
	more="A face can't have a name and be discarded, so Sift clears the name first."
	confirmLabel="Discard"
	destructive={false}
	onconfirm={() => void setAside()}
/>

<ConfirmDialog
	bind:open={confirmRemove}
	{...deleteFacesAsks(acting.length)}
	more="Delete anything that isn't a face, or a face that's too blurry or small to recognize."
	confirmLabel="Delete permanently"
	destructive
	onconfirm={() => void remove()}
/>

{#snippet tabAnswers()}
	<SplitButton
		tone="primary"
		icon="check"
		disabled={bulking || leadCount === 0}
		why={{ heading: 'Yes', sentence: onThisTab === 0 ? GREYED.noFaces : '' }}
		trailingLabel="More choices for these faces"
		onclick={() => press(true, leadScope)}
	>
		{bulking ? 'Answering\u2026' : `Yes (${leadCount.toLocaleString()})`}
		{#snippet menu()}
			<VerbMenuItems verbs={tabRows} ids={picked} />
		{/snippet}
	</SplitButton>
{/snippet}

{#snippet tabNo()}
	<SplitButton
		icon="close"
		disabled={bulking}
		leadDisabled={picked.length === 0}
		why={{
			heading: `Not ${first}`,
			sentence: picked.length === 0 && !bulking ? GREYED.nothingSelected : ''
		}}
		trailingLabel="More choices for these faces"
		onclick={() => press(false, 'picked')}
	>
		{bulking
			? 'Answering\u2026'
			: picked.length > 0
				? `Not ${first} (${picked.length.toLocaleString()})`
				: `Not ${first}`}
		{#snippet menu()}
			<VerbMenuItems verbs={noRows} ids={picked} />
		{/snippet}
	</SplitButton>
{/snippet}

<ConfirmDialog
	bind:open={confirmBulkNo}
	title={pendingNo?.count === 1
		? 'Clear the name from this face?'
		: `Clear the name from ${(pendingNo?.count ?? 0).toLocaleString()} faces?`}
	consequence={(pendingNo?.count === 1
		? `This clears the name from the face, and Sift won't suggest ${personName || 'that Person'} for it again. `
		: `This clears the name from these faces, and Sift won't suggest ${personName || 'that Person'} for them again. `) +
		"This doesn't change your files, and you can undo it in History."}
	confirmLabel={personName ? `Clear the name ${personName}` : 'Clear the name'}
	destructive={false}
	onconfirm={() => {
		if (pendingNo) void answer(false, pendingNo.scope, pendingNo.ids);
	}}
/>

<MoveFacesDialog
	bind:open={moving}
	count={acting.length}
	fromPileId=""
	onmove={(target) => void move(target)}
/>

<style>
	.faces {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(7rem, 1fr));
		gap: var(--space-2);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.faces :global(.face) {
		position: relative;
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		inline-size: 100%;
		padding: var(--space-1);
		border: 1px solid transparent;
		background: var(--sift-surface-2);
		color: var(--sift-ink-3);
		font: var(--text-label);
		transition: background var(--dur-instant) var(--ease);
	}

	.faces :global(.face:hover) {
		background: var(--sift-surface-3);
	}

	.faces :global(.face.waiting) {
		border-color: var(--sift-line-strong);
	}

	.faces :global(.face img) {
		inline-size: 100%;
		aspect-ratio: 1;
		border-radius: var(--radius-sm);
		object-fit: cover;
		background: var(--sift-surface-3);
	}

	.foot {
		display: grid;
		grid-template-columns: 1fr auto 1fr;
		align-items: center;
		gap: var(--space-1);
	}

	.marks {
		display: flex;
		align-items: center;
		gap: var(--space-1);
	}

	.told {
		pointer-events: auto;
	}

	.when {
		inline-size: 100%;
		text-align: center;
		font: var(--text-micro);
	}

	.row {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}
</style>
