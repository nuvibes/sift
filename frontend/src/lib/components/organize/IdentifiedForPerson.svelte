<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	/*
	 * One person's decided faces, in full, so one face can be answered for: a wrong name is always
	 * wrong on a particular appearance. Agree says yes to a face Sift proposed; Take off says it is
	 * not them, remembered so the suggestion does not come round again. A face opens its file at
	 * the moment it was found.
	 */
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
	import {
		ActionBar,
		ConfirmDialog,
		ContextMenu,
		Empty,
		FaceMark,
		Hint,
		Pressable,
		Problem,
		Selection,
		SplitButton,
		TileGesture,
		TILE_ID,
		VerbButtons,
		VerbMenuItems,
		VerbMore
	} from '$lib/components/common';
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

	/*
	 * Two tabs, the work first: a face Sift asks about, and a face with the name on it. Who gave
	 * the name is the face's own detail (`namedHow`), never a tab.
	 */
	const SHOWN = [
		{
			key: 'suggested',
			title: 'Needs your input',
			blurb: "Sift isn't sure about these faces. Confirm the ones that are right."
		},
		{
			key: 'named',
			title: 'Recognized',
			blurb: 'Faces recognized as this person appear here.'
		}
	] as const;

	type Shown = (typeof SHOWN)[number]['key'];

	/* Counted by the server on the same read, so the row arrives whole; null draws no number. */
	let counts = $state<Record<Shown, number> | null>(null);
	let total = $state(0);

	/* From the address, so it survives a refresh and a shared link. The two words a named face had
	   a tab under still open the one wall. */
	const asked = $derived.by(() => {
		const word = page.url.searchParams.get('show');
		if (word === 'matched' || word === 'confirmed') return 'named';
		return SHOWN.find((one) => one.key === word)?.key;
	});
	/*
	 * With no tab in the address, the first with something on it, the guesses winning whenever
	 * there are any. `counts` arrives with the first answer, so this settles by the second pass.
	 */
	const show = $derived<Shown>(
		asked ??
			(counts === null
				? 'suggested'
				: ((SHOWN.find((one) => (counts as Record<Shown, number>)[one.key] > 0)?.key ??
						'suggested') as Shown))
	);
	/** The tab showing, as its own row of SHOWN: its title and its sentence. */
	const showing = $derived(SHOWN.find((one) => one.key === show) ?? SHOWN[0]);
	let loading = $state(true);
	let missing = $state(false);
	/* A failure that is NOT "there is nothing here". See `isMissing`. */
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

	/** The face a right-click was aimed at, while its menu is open. Not a selection. See `aimAt`. */
	let aimed = $state<string | null>(null);
	/*
	 * What the verbs are ABOUT: the aimed face, or the selection, so a dim row is judged on the
	 * same faces.
	 */
	const aiming = $derived(aimed ? [aimed] : picked);
	/** What the verb somebody chose is about, recorded when they choose it. See the pile's note. */
	let acting = $state<string[]>([]);

	/*
	 * Which tab this person was opened from; `tabOpenedFrom` refuses a name that is not a tab here.
	 */
	const opened = $derived(
		tabOpenedFrom(
			heldBoard.found?.queues ?? [],
			'known-people',
			address.url.searchParams.get('via')
		) ?? 'known-people'
	);

	/* Off the answer, not its first face: an empty tab has none. */
	let personName = $state<string | null>(null);

	/*
	 * Which of some faces Sift is asking about. A function of the ids: by the time the action runs
	 * the menu has closed and the aim is gone.
	 */
	const proposalsIn = (ids: readonly string[]) =>
		faces.filter(
			(face) => ids.includes(face.track_id) && face.person_id && face.attribution === 'suggested'
		);

	/* A face whose person this account may not be told about is left out. */
	const namedIn = (ids: readonly string[]) =>
		faces.filter((face) => ids.includes(face.track_id) && face.person_id);

	const agreeable = $derived(proposalsIn(aiming));
	const undoable = $derived(namedIn(aiming));
	/** The question counts what was chosen: the menu that asked has let its aim go by then. */
	const clearing = $derived(namedIn(acting));

	/*
	 * No naming here: everything already has a name, and a named face is not asked about, so its
	 * bar leads with clearing the name. The two rows that can apply to nothing are dim rather than
	 * dropped, so the rows do not move under the pointer.
	 */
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
	/* The tab's own answer and Delete keep their words; the rest go behind the door. */
	const shape = $derived(barShape(verbs));

	/* Right-clicking AIMS at a face without picking it, so the bar does not rise over the menu. */
	function aimAt(trackId: string) {
		aimed = selection.has(trackId) ? null : trackId;
	}

	/* Where this wall was left, in the address (`$lib/grid/anchor`); `path` is captured once. */
	const path = address.url.pathname;
	let arriving = true;

	/**
	 * Keep the address in step with where the page landed, through `land` in the same step as the
	 * rows, or the effect watching the offset would ask again for the page just handed.
	 */
	function settle(at: number, first: string | null | undefined) {
		paging.land(at);
		rememberAnchor(address.url, path, first, at);
	}

	async function load() {
		if (!personId) return;
		failed = false;
		let overtaken = false;
		try {
			/* Filtered by the server, per tab, so each tab and its pager count the same faces. */
			const id = personId;
			const tab = show;
			const page = await paging.fill(
				`${id}\n${tab}`,
				() => faces,
				(query) => {
					// "Looking..." only when a request goes out: a landing or a trim asks nothing.
					loading = true;
					return identifiedForPerson(id, query, tab === 'named' ? NAMED : [tab]);
				},
				(answer) => ({ rows: answer.items, total: answer.total, offset: answer.offset })
			);
			// Overtaken by a newer read, which finishes this one's work: the loading line too.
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
			/* Only a 404 says the person has gone: either tab is routinely empty. */
			missing = false;
			settle(page.offset, faces[0]?.track_id);
		} catch (error) {
			// Only a 404 says these have gone. Anything else is a fault.
			missing = isMissing(error);
			failed = !missing;
			faces = [];
			total = 0;
		} finally {
			if (!overtaken) loading = false;
		}
	}

	/* Not state: writing it would make the effect below depend on what it writes. */
	let shownLast = untrack(() => show);

	$effect(() => {
		void personId;
		void show;
		void paging.offset;
		void paging.size;
		/* A different tab starts again at the top, or it would land past the end of a short one. */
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
			// UNTRACKED: this effect's own answer writes the address.
			paging.arrive(untrack(() => anchorIn(address.url)));
		}
		/*
		 * UNTRACKED: tracked, `land` clearing the anchor would ask again for the page just landed.
		 */
		untrack(() => void load());
	});

	async function agree() {
		const agreeing = proposalsIn(acting);
		if (agreeing.length === 0) return;
		busy = true;
		try {
			// What the verb was HANDED: the closing menu has already emptied `aiming`.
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
			toasts.show("Those faces couldn't be confirmed", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

	/*
	 * Set aside, move and remove, offered here too: being named does not change a useless crop.
	 * Setting aside and moving take the name off on the way through.
	 */
	/**
	 * The answer is passed in so what was LEFT OUT (a vaulted face skipped) is said in one place.
	 */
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
			toasts.show("Those faces couldn't be deleted", { tone: 'error' });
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
			toasts.show("Those faces couldn't be discarded", { tone: 'error' });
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
			toasts.show("Those faces couldn't be moved", { tone: 'error' });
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
					thing('person', personId, personName ?? 'this person')
				]
			});
			await load();
		} catch {
			toasts.show("Those names couldn't be cleared", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

	/*
	 * The tab's own answers, on the tab line, shaped like the group screen's "Add as person": what
	 * is picked, this page, or the whole tab, which the server filters (`RunWrite`). A named face
	 * is not asked about, so its tab has the No alone. One receipt a press.
	 */
	let bulking = $state(false);

	/** How many are on this tab in all: its own count, which the server sent with the page. */
	const onThisTab = $derived(counts?.[show] ?? 0);
	/** Every face on this page, for the answers about the page. */
	const onPage = $derived(faces.map((face) => face.track_id));

	type RunScope = components['schemas']['RunScope'];

	/** A No waiting on its confirmation: which faces, and how many that is. */
	let pendingNo = $state<{ scope: RunScope; ids: string[]; count: number } | null>(null);
	let confirmBulkNo = $state(false);

	/** The faces one scope is about, and how many; `all` names none and counts the tab. */
	function scoped(scope: RunScope): { ids: string[]; count: number } {
		if (scope === 'all') return { ids: [], count: onThisTab };
		const ids = scope === 'picked' ? picked : onPage;
		return { ids: [...ids], count: ids.length };
	}

	/* The doors, the scope in the body. Each answers with its receipt, for Undo, or that it goes on
	 * as a task; and with what to say of either. */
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

	/* A long answer goes on as a task: the buttons stay busy and the faces leave as it reaches them. */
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
			toasts.show(yes ? "Those faces couldn't be confirmed" : "Those names couldn't be cleared", {
				tone: 'error'
			});
		} finally {
			bulking = false;
		}
	}

	/** A Yes goes immediately; a No asks first, because it takes a name off every face it is about. */
	function press(yes: boolean, scope: RunScope) {
		const { ids, count } = scoped(scope);
		if (yes) void answer(true, scope, ids);
		else {
			pendingNo = { scope, ids, count };
			confirmBulkNo = true;
		}
	}

	/** The Yes's main half: what is picked, or the whole page when nothing is. */
	const leadScope = $derived<RunScope>(picked.length > 0 ? 'picked' : 'page');
	const leadCount = $derived(picked.length > 0 ? picked.length : onPage.length);

	/*
	 * The group screen's words (`PileDetail`'s `pageRows`), with "in this tab" for "in this group".
	 */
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

	/** The No's rows for the named tab: the page, the selection, or every face of the tab. */
	const noRows = $derived(tabRows.find((row) => row.id === 'no')?.children ?? []);

	function pressed(face: Sighting, event: MouseEvent) {
		/*
		 * Read BEFORE the click is applied, or letting go of the last selected face opens the file.
		 */
		if (gesture.handled(face.track_id, event)) return;
		// At the moment of the picture pressed, not the first frame the face was seen in.
		openAsset(face.asset_id, [], face.picture_ms);
	}

	const first = $derived((personName ?? '').trim().split(/\s+/)[0] || 'them');

	/* What a face is: a question, or how its name came in. */
	function describe(face: Sighting): string {
		return face.attribution === 'suggested' ? 'Needs your input' : namedHow(face);
	}

	/* Who gave the name, and how sure Sift was where Sift gave it. */
	function namedHow(face: Sighting): string {
		if (face.named_by === 'person') return 'Named by hand';
		if (face.confidence == null) return 'Recognized by Sift';
		return `Recognized by Sift, ${Math.round(face.confidence * 100)}% sure`;
	}

	const learnsFrom = $derived(`Sift uses this face to recognize ${first}`);

	/* The sweep reads the id off whatever is under the pointer, so it has to be in the DOM. */
	const sweepable = (trackId: string) => ({ [TILE_ID]: trackId });

	/* Every tab is a real address, so Back steps between them. */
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

<!-- `known-people`, the queue's name, so the trail can step back to the tab pressed. -->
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
		<!--
		Titled with the person's name. The tabs are this person's faces in two walls, as one page with one
		scrolling region, which is what the page size is measured against.
		-->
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
		<!-- In the frame's foot, where every screen in Sift keeps it. -->
		<Pager {...paging.asPager(faces.length, total, 'appearances')} />
	{/snippet}

	<!-- Only while nothing is on screen: a reload after a decision keeps what is drawn. -->
	{#if loading && faces.length === 0 && total === 0}
		<PanelLoading of="faces" />
	{:else if missing}
		<Empty scope="page" icon="person" title="These faces have moved">
			These faces may have been renamed or undone since this page was opened.
		</Empty>
	{:else if failed}
		<Problem
			message="Those faces couldn't be loaded, and they're still there. Try again in a moment."
		/>
	{:else if total === 0}
		<!-- An empty TAB, which is not an empty person. -->
		<Empty scope="page" icon="person" title={show === 'suggested' ? 'Up to date' : 'No faces yet'}>
			{show === 'suggested'
				? 'Sift has no faces to ask about for this person. Faces Sift is unsure about appear here.'
				: showing.blurb}
		</Empty>
	{:else}
		<!-- No count line: the lit tab carries the number. One scrolling region, the page's own, or
		     `CardPaging` would measure against a nested box. -->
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
							<!--
							Under the crop rather than over it, since the crop is what is being judged.
							Only a question wears a mark; a named face says how its name came in when its
							foot is pointed at.
							-->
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
		<!-- The same declared list every face on this wall offers on a right-click. -->
		<div class="row"><VerbButtons verbs={shape.named} ids={picked} /></div>
	{/snippet}
	{#snippet overflow()}
		<VerbMore verbs={shape.rest} ids={picked} noun="face" />
	{/snippet}
</ActionBar>

<ConfirmDialog
	bind:open={confirmUndo}
	title={clearing.length === 1 ? 'Clear this name?' : `Clear ${clearing.length} names?`}
	consequence={`Sift won't suggest ${personName || 'that person'} for ${clearing.length === 1 ? 'this face' : 'these faces'} again. ` +
		'Nothing is deleted and no file is touched.'}
	confirmLabel={personName ? `Clear the name ${personName}` : 'Clear the name'}
	destructive={false}
	onconfirm={() => void undo()}
/>

<ConfirmDialog
	bind:open={confirmAside}
	title="Discard these faces?"
	consequence={'These faces lose their name and move to Discarded, where you can restore them. Nothing is ' +
		'deleted and no file is touched.'}
	more="A face can't be both named and discarded, so it loses its name first."
	confirmLabel="Discard"
	destructive={false}
	onconfirm={() => void setAside()}
/>

<ConfirmDialog
	bind:open={confirmRemove}
	{...deleteFacesAsks(acting.length)}
	more="Delete anything that was never a face, or a face too blurred or small to recognize."
	confirmLabel="Delete permanently"
	destructive
	onconfirm={() => void remove()}
/>

<!-- The tab's own answers, at the far end of the tab line. -->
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

<!-- Never the page unasked: the No is about the faces picked, and the page is behind the arrow. -->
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
		? `The face loses the name, and Sift won't suggest ${personName || 'that person'} for this face again. `
		: `Each face loses the name, and Sift won't suggest ${personName || 'that person'} for these faces again. `) +
		'Nothing is deleted, no file is touched, and you can undo this from History.'}
	confirmLabel={personName ? `Clear the name ${personName}` : 'Clear the name'}
	destructive={false}
	onconfirm={() => {
		/* Left in place rather than cleared: the dialog is still closing, and a title reading
		   "0 faces" for the length of its fade is a sentence nobody asked for. The next No
		   replaces it. */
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

	/* `:global`, because the class is handed to a component and lands in its scope. Feedback
	   `none`:
	   a lift in a dense wall shifts the neighbours. */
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

	/* A proposal reads differently from a decision, so the few still asking stand out. */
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

	/* Three columns, so the timestamp stays centred whether or not the face wears marks. */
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

	/* The whole foot answers the pointer, not its few digits. */
	.told {
		pointer-events: auto;
	}

	/* Its own rule, or it would draw as the tick's blue circle over the picture. */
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
