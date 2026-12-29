<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import {
		Button,
		Checkbox,
		ConfirmDialog,
		FaceMark,
		Fold,
		PickDialog,
		Pressable,
		type Choice,
		FirstFew,
		MenuButton,
		ShowMore,
		VerbMenuItems,
		Scroller,
		Tooltip,
		Hint
	} from '$lib/components/common';
	import Icon from '$lib/components/Icon.svelte';
	import type { Verb } from '$lib/components/common/verbs';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { SideScroll } from '$lib/components/common/side-scroll.svelte';
	/*
	 * Who is in this file, as faces. A face with no name is drawn as one and nothing asks why: the
	 * server has settled who this account may be told about. Absent when there is nothing.
	 */
	import {
		facesOf,
		formatRange,
		cropUrl,
		nameFaces,
		rejectFace,
		removeFaces,
		setAsideFaces,
		type Sighting
	} from '$lib/people/faces.svelte';
	import { goto } from '$app/navigation';
	import { Note, PressSize } from '$lib/components/common';
	import { loadRunNowGroups, runNow, runNowGroups } from '$lib/jobs/run-now.svelte';
	import { typedPerson, whoIs } from '$lib/people/typed-person';
	import { peopleNamed, people as peopleStore } from '$lib/people/people.svelte';
	import { personRow } from '$lib/people/person-row';
	import { faceVerbs, ONE_FACE_SAYS, oneFaceSays } from '$lib/components/faces/verbs';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { pileHref } from '$lib/organize/addresses';
	import { decided } from '$lib/organize/organize.svelte';
	import { pageOf } from '$lib/entity/related.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { announceSkipped } from '$lib/library/bulk';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import {
		faceRemovalConfirmSkipped,
		recallInterfaceState,
		skipFaceRemovalConfirm
	} from '$lib/shell/interface-state.svelte';
	import { sentenceOf } from '$lib/tips/hints';

	interface Props {
		id: string;
		seekable?: boolean;
		/** A new object each time, so the same face twice works. */
		onseek?: (moment: { ms: number }) => void;
	}

	let { id, seekable = false, onseek }: Props = $props();

	let faces = $state<Sighting[]>([]);
	/* False only for a file still waiting for its first look; no faces after one says nothing. */
	let looked = $state(true);
	/* Why no look is coming, where the file's read gave up for good. */
	let whyNot = $state<string | null>(null);
	let busy = $state(false);
	let confirmRemove = $state(false);
	let confirmAside = $state(false);
	let naming = $state(false);

	/**
	 * ONE box for both questions, one key (`confirm.face_removal`); reset on open, written on
	 * press.
	 */
	let stopAsking = $state(false);

	/* Read early; until it lands the guard stays. */
	$effect(() => {
		if (session.isAdmin) void recallInterfaceState();
	});

	/*
	 * The face a destructive verb was pressed on, outliving the press until the dialog is answered.
	 */
	let aimed = $state<Sighting | null>(null);

	/**
	 * Every verb for one face, as buttons on its card: name (an admin's), take a name off only
	 * where the name is visible, open its group only while the pile still exists. A face with a
	 * person on it is in no group by design, so that place goes to the person instead.
	 */
	function verbsFor(face: Sighting): Verb[] {
		const grouped = groupOf(face);
		const person = grouped ? null : face.person_id;
		const aim = (act: () => void) => () => {
			aimed = face;
			act();
		};
		/* The ones a face cannot take are disabled with their reason, so presses stay in place. */
		const why: Partial<Record<string, string>> = {
			'show-group': grouped ? undefined : turnedAway(face) ? TURNED : NOT_IN_A_GROUP,
			undo: face.person_id ? undefined : NOT_NAMED
		};
		return faceVerbs({
			showGroup: aim(() => {
				if (grouped) void openTheGroup(grouped);
			}),
			name: session.isAdmin ? aim(askWhoThisIs) : undefined,
			undo: aim(() => {
				if (face.person_id) void takeTheNameOff();
			}),
			who: face.person_name ?? undefined,
			setAside: aim(askOrSetAside),
			remove: aim(askOrRemove)
		}).map((verb) => {
			if (verb.id === 'show-group' && person) {
				return {
					...verb,
					label: SHOW_PERSON,
					icon: 'person',
					disabled: busy,
					run: () => void goto(pageOf('person', person))
				};
			}
			const cannot = why[verb.id];
			return cannot === undefined
				? { ...verb, disabled: busy }
				: { ...verb, disabled: true, why: cannot };
		});
	}

	/**
	 * What a phone's row opens: the card's play and its doors, then the card's verbs, each saying
	 * under it what its tooltip says. The doors alone for a guest.
	 */
	function rowVerbs(face: Sighting): Verb[] {
		const play: Verb[] =
			seekable && onseek
				? [
						{
							id: 'play',
							label: `Play from ${formatRange(face.picture_ms, face.picture_ms)}`,
							icon: 'play_arrow',
							run: () => onseek({ ms: face.picture_ms })
						}
					]
				: [];
		const acts = verbsFor(face).filter(
			(verb) => session.isAdmin || (verb.id === 'show-group' && !verb.disabled)
		);
		return [
			...play,
			...acts.map((verb) => ({ ...verb, note: verb.why ? undefined : oneFaceSays(verb.id) }))
		];
	}

	const few = new FirstFew(() => faces.length);

	/* Two functions sharing the QUESTION, not the act. */
	function askOrSetAside(): void {
		if (faceRemovalConfirmSkipped()) {
			void setAside();
			return;
		}
		stopAsking = false;
		confirmAside = true;
	}

	function askOrRemove(): void {
		if (faceRemovalConfirmSkipped()) {
			void remove();
			return;
		}
		stopAsking = false;
		confirmRemove = true;
	}

	/* Fills `peopleStore` on opening, or the sheet opens on "Nothing matched." */
	function askWhoThisIs(): void {
		void peopleStore.load();
		naming = true;
	}

	/* Turned past the quality bar's angle: kept to be named, never named by Sift alone. */
	function turnedAway(face: Sighting): boolean {
		return face.turned === true;
	}

	const TURNED = 'Turned away from the camera';
	/* An unnamed face waits for the grouping an Identify run ends with, never in no group for good. */
	const NOT_IN_A_GROUP = 'Not in a group yet. The next Identify run groups this face.';
	const NOT_NAMED = 'Not named yet';
	const SHOW_PERSON = 'Show this person';
	const NOT_LOOKED = "Sift hasn't looked for faces in this file yet";

	/* The file's own Run task press for Faces, where this account may press it. */
	$effect(() => {
		if (session.isAdmin) loadRunNowGroups();
	});
	const identify = $derived(
		runNowGroups()
			.filter((group) => group.family === 'identify')
			.flatMap((group) =>
				group.passes
					.filter((pass) => pass.key === 'faces')
					.map((pass) => ({ label: group.label, help: pass.help, key: pass.key }))
			)[0] ?? null
	);

	/* The group a face waits in while it still exists, for every door onto it. */
	function groupOf(face: Sighting): Sighting | null {
		return face.pile_id && face.pile_status ? face : null;
	}

	/* From the one function that knows where a pile lives. */
	function groupHref(face: Sighting): string | null {
		const grouped = groupOf(face);
		return grouped?.pile_id ? pileHref({ id: grouped.pile_id, status: grouped.pile_status }) : null;
	}

	/* A verb runs a handler, so it navigates; the name is the anchor. */
	async function openTheGroup(face: Sighting): Promise<void> {
		const href = groupHref(face);
		if (href) await goto(href);
	}

	const searchPeople = async (typed: string) => (await peopleNamed(typed)).map(personRow);
	/* Through `personRow`, so a row has its face. */
	const personChoices = $derived(peopleStore.items.map(personRow));

	/**
	 * One face, one person; the rest of its group is named with it, which `changed` counts, and it is
	 * read: the server skips a face that already carries somebody.
	 */
	async function nameIt(chosen: Choice[]) {
		const face = aimed;
		const who = chosen[0];
		if (!face || !who || busy) return;
		busy = true;
		try {
			const done = await nameFaces([face.track_id], whoIs(who), true);
			const named = { id: done.person_id ?? who.id, name: done.person_name ?? who.name };
			if (done.skipped > 0) {
				// Before the "already named" reading: a face left out by the vault is not that.
				announceSkipped(done, 'face');
			} else if (done.changed === 0) {
				toasts.show('That face already has a name', { tone: 'info' });
			} else if (done.changed > 1) {
				toasts.show(
					[
						'That face is ',
						thing('person', named.id, named.name),
						done.changed === 2
							? '. 1 more face from the same group is named too.'
							: `. ${counted(done.changed - 1)} more faces from the same group are named too.`
					],
					{
						tone: 'success',
						action: { label: 'Open', run: () => void goto(`/people/${named.id}`) }
					}
				);
			} else {
				toasts.show(['That face is ', thing('person', named.id, named.name), ' now'], {
					tone: 'success'
				});
			}
			await reload();
		} catch {
			toasts.show("That face couldn't be named", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

	/* No toast: the sheet reports once, by what it goes on to do. */
	function makePerson(name: string): Promise<Choice> {
		return Promise.resolve(typedPerson(name));
	}

	async function reload() {
		const found = await facesOf(id);
		({ faces, looked } = found);
		whyNot = found.why_not ?? null;
	}

	async function takeTheNameOff() {
		const face = aimed;
		if (!face?.person_id || busy) return;
		busy = true;
		try {
			const answer = await rejectFace(face.track_id, face.person_id);
			decided("That face's name is cleared", answer.decision_id ?? null, { after: reload });
			await reload();
		} catch {
			toasts.show("That face's name couldn't be cleared", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

	/* Written here, before the act: "stop asking" is true either way. */
	function confirmedAside(): void {
		if (stopAsking) skipFaceRemovalConfirm();
		void setAside();
	}

	function confirmedRemove(): void {
		if (stopAsking) skipFaceRemovalConfirm();
		void remove();
	}

	async function setAside() {
		const face = aimed;
		if (!face || busy) return;
		busy = true;
		try {
			const done = await setAsideFaces([face.track_id]);
			if (done.skipped > 0) announceSkipped(done, 'face');
			else toasts.show('That face has been discarded', { tone: 'success' });
			await reload();
		} catch {
			toasts.show("That face couldn't be discarded", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

	async function remove() {
		const face = aimed;
		if (!face || busy) return;
		busy = true;
		try {
			const done = await removeFaces([face.track_id]);
			if (done.skipped > 0) announceSkipped(done, 'face');
			else toasts.show('That face has been deleted', { tone: 'success' });
			await reload();
		} catch {
			toasts.show("That face couldn't be deleted", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

	/* A string, so a replaced record object does not re-run everything. */
	const heldId = $derived(id);

	$effect(() => {
		// Cleared before the request, or the last file's faces sit under the new picture.
		const wanted = heldId;
		faces = [];
		looked = true;
		whyNot = null;
		void facesOf(wanted).then((found) => {
			if (wanted === heldId) {
				({ faces, looked } = found);
				whyNot = found.why_not ?? null;
			}
		});
	});

	/*
	 * Names land on faces long after the scan, so the library bell re-reads
	 * (`FaceService.rematch`).
	 */
	reloadOnLibraryChange(() => reload());

	/* `SideScroll`, shared with the lookalikes strip. */
	const strip = new SideScroll();

	$effect(() => strip.watch());
</script>

<!--
One face across: crop left, name top, verbs bottom right. No context menu: every verb is a button.
-->
{#snippet picture(face: Sighting)}
	<img src={cropUrl(face)} alt="" loading="lazy" />
{/snippet}

<!-- The name OVER the press, as a sibling, since a link cannot sit inside a button. -->
{#snippet nameAndWhen(face: Sighting)}
	{@const grouped = groupHref(face)}
	<span class="beside">
		<!-- Only the mark for a QUESTION beside the name. -->
		<span class="naming">
			{#if face.person_id && face.person_name}
				<a class="who goes" href={pageOf('person', face.person_id)}>{face.person_name}</a>
				{#if face.attribution === 'suggested'}
					<FaceMark size="small" />
				{/if}
				{@render turnedMark(face)}
			{:else if grouped}
				<Tooltip label="Show the face group" placement="top">
					<a class="who goes" href={grouped}>Not named yet</a>
				</Tooltip>
				{@render turnedMark(face)}
			{:else}
				<span class="who">{face.person_name ?? 'Not named yet'}</span>
				{@render turnedMark(face)}
			{/if}
		</span>
		{#if seekable && onseek}
			<span class="when">{formatRange(face.started_ms, face.ended_ms)}</span>
		{/if}
	</span>
{/snippet}

<!--
Turned away: matched, but never grouped or a reference; a mark, so the card keeps its shape.
-->
{#snippet turnedMark(face: Sighting)}
	{#if turnedAway(face)}
		<Tooltip label={TURNED} placement="top">
			<span class="turned"><Icon name="face_left" size={14} label={TURNED} /></span>
		</Tooltip>
	{/if}
{/snippet}

{#snippet verbButton(face: Sighting, verb: Verb)}
	<!-- A face card's own presses, on a card that is itself small: the small ones. -->
	<Hint
		heading={verb.why ? verb.label : (oneFaceSays(verb.id) ?? verb.label)}
		sentence={verb.why ? sentenceOf(verb.why) : ''}
		placement="top"
	>
		<PressSize size="small">
			<Button
				tone={verb.destructive ? 'danger-ghost' : 'ghost'}
				icon={verb.icon}
				iconFilled={verb.filled ?? false}
				aria-label={verb.label}
				disabled={verb.disabled ?? false}
				onclick={() => verb.run?.([face.track_id])}
			/>
		</PressSize>
	</Hint>
{/snippet}

<!-- A phone's row: the face, who it is, and one press that opens everything the card holds. -->
{#snippet asRow(face: Sighting)}
	{@const verbs = rowVerbs(face)}
	{@const name = face.person_name ?? NOT_NAMED}
	{#snippet said()}
		{@render picture(face)}
		<span class="said">
			<span class="naming">
				<span class="called">{name}</span>
				{#if face.person_name && face.attribution === 'suggested'}
					<FaceMark size="small" />
				{/if}
				{@render turnedMark(face)}
			</span>
			{#if seekable && onseek}
				<span class="when">{formatRange(face.started_ms, face.ended_ms)}</span>
			{/if}
		</span>
	{/snippet}
	{#if verbs.length > 0}
		<MenuButton label={name}>
			{#snippet trigger({ props })}
				<Pressable {...props} class="row" radius="md" feedback="wash">
					{@render said()}
					<Icon name="more_vert" size={18} />
				</Pressable>
			{/snippet}
			<VerbMenuItems {verbs} ids={[face.track_id]} />
		</MenuButton>
	{:else}
		<div class="row">{@render said()}</div>
	{/if}
{/snippet}

{#snippet crop(face: Sighting)}
	{@const acts = session.isAdmin ? verbsFor(face) : []}
	{@const keeps = acts.filter((verb) => !verb.destructive)}
	{@const destroys = acts.filter((verb) => verb.destructive)}
	<!--
	The whole card is the press; the verbs are a sibling raised over it, their room taken by
	`.beside`.
	-->
	<div
		class="card"
		class:acting={acts.length > 0}
		style:--verbs={acts.length}
		style:--apart={destroys.length > 0 && keeps.length > 0 ? 1 : 0}
	>
		{#if seekable && onseek}
			<!-- `Pressable`, from the moment of the PICTURE. -->
			<Pressable
				class="whole"
				radius="md"
				feedback="wash"
				onclick={() => onseek({ ms: face.picture_ms })}
				aria-label={`Play from ${formatRange(face.picture_ms, face.picture_ms)}`}
			>
				{@render picture(face)}
			</Pressable>
		{:else if groupOf(face)}
			<!-- A photograph's card presses through to the face's group. -->
			<Pressable
				class="whole"
				radius="md"
				feedback="wash"
				onclick={() => void openTheGroup(face)}
				aria-label={`Show the face group for ${face.person_name ?? 'this face'}`}
			>
				{@render picture(face)}
			</Pressable>
		{:else}
			<div class="whole">{@render picture(face)}</div>
		{/if}
		{@render nameAndWhen(face)}
		{#if acts.length > 0}
			<!--
			The same five verbs on every face, disabled with a reason where they do not apply.
			Discard and
			Delete carry `ONE_FACE_SAYS`; the destructive one comes last, a step apart.
			-->
			<div class="doings">
				{#each keeps as verb (verb.id)}{@render verbButton(face, verb)}{/each}
				{#if destroys.length > 0}
					<span class="apart" class:alone={keeps.length === 0}>
						{#each destroys as verb (verb.id)}{@render verbButton(face, verb)}{/each}
					</span>
				{/if}
			</div>
		{/if}
	</div>
{/snippet}

<!-- One snippet for both questions, worded for the stronger verb; the whole row is the control. -->
{#snippet dontAsk()}
	<div class="again">
		<Pressable
			class="tick"
			feedback="wash"
			radius="md"
			aria-pressed={stopAsking}
			onclick={() => (stopAsking = !stopAsking)}
		>
			<Checkbox state={stopAsking ? 'on' : 'off'} mark />
			<span>Don't ask me again before discarding or deleting a face</span>
		</Pressable>
	</div>
{/snippet}

{#snippet arrow(way: -1 | 1, name: 'chevron_left' | 'chevron_right', words: string)}
	<!-- Named shared buttons, reachable by everybody, at the shared pace (`nudgeDelay`). -->
	<Tooltip label={words}>
		<Button
			tone="ghost"
			icon={name}
			iconSize={16}
			tall
			aria-label={words}
			onclick={() => strip.nudge(way)}
			onpointerenter={() => strip.nudge(way)}
			onpointerleave={strip.stop}
			onpointerdown={() => strip.nudge(way)}
			onpointerup={strip.stop}
		/>
	</Tooltip>
{/snippet}

{#if faces.length === 0 && !looked}
	<!-- Never looked at is not the same as nobody found; the press is the file's own Run task. -->
	<section class="faces unlooked" aria-label="Faces in this file">
		<!-- A read that gave up for good: its sentence, and no press that would wait for ever. -->
		{#if whyNot !== null}
			<Note>{whyNot}</Note>
		{:else}
			<Note>{NOT_LOOKED}</Note>
		{/if}
		{#if identify && session.isAdmin && whyNot === null}
			{@const pass = identify}
			<Tooltip label={pass.help} placement="top">
				<Button tone="ghost" onclick={() => void runNow([id], pass.key)}>
					{pass.label}
				</Button>
			</Tooltip>
		{/if}
	</section>
{/if}

{#if faces.length > 0}
	<section class="faces" aria-label="Faces in this file">
		<Fold section summary="Who is in this file" remember="sift.file.fold.faces" weight={450}>
			{#if phoneWidth.yes}
				<ul class="listed">
					{#each few.of(faces) as face (face.track_id)}
						<li>{@render asRow(face)}</li>
					{/each}
				</ul>
				<ShowMore of={few} noun="faces" />
			{:else}
				<div class="strip">
					{#if strip.canBack}{@render arrow(-1, 'chevron_left', 'Earlier faces')}{/if}
					<Scroller horizontal onviewport={strip.take}>
						<ul>
							{#each faces as face (face.track_id)}
								<li>
									{@render crop(face)}
								</li>
							{/each}
						</ul>
					</Scroller>
					{#if strip.canOn}{@render arrow(1, 'chevron_right', 'Later faces')}{/if}
				</div>
			{/if}
		</Fold>
	</section>

	<!-- The sheet "Add to > Person" opens. -->
	<PickDialog
		bind:open={naming}
		title="Who is this?"
		subject="Name the face so Sift can recognize this person in other files. Sift adds this file to the person you choose."
		choices={personChoices}
		onsearch={searchPeople}
		placeholder="Who"
		createLabel="Create"
		kind="person"
		confirmLabel={() => 'Name this face'}
		onpick={(chosen: Choice[]) => void nameIt(chosen)}
		oncreate={makePerson}
	/>

	<!-- One question in two words; the verb on the button is the card's word. -->
	<ConfirmDialog
		bind:open={confirmAside}
		title="Discard this face?"
		consequence={ONE_FACE_SAYS['set-aside']}
		confirmLabel="Discard"
		onconfirm={confirmedAside}
	>
		{#snippet below()}
			{@render dontAsk()}
		{/snippet}
	</ConfirmDialog>

	<ConfirmDialog
		bind:open={confirmRemove}
		title="Delete this face?"
		consequence={ONE_FACE_SAYS.remove}
		confirmLabel="Delete"
		destructive
		onconfirm={confirmedRemove}
	>
		{#snippet below()}
			{@render dontAsk()}
		{/snippet}
	</ConfirmDialog>
{/if}

<style>
	/* The column holding these owns the gap (`.under` in `AssetView`). */
	.faces {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	/* The sentence at the start, its press at the end. */
	.unlooked {
		flex-direction: row;
		align-items: center;
		justify-content: space-between;
	}

	.strip {
		display: flex;
		align-items: stretch;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	.strip :global(.scroll-root) {
		min-inline-size: 0;
		flex: 1 1 auto;
	}

	/* ONE ROW, or thirty sightings would be four rows of crops. */
	ul {
		display: flex;
		flex-wrap: nowrap;
		gap: var(--space-2);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	/* A phone's rows, one under another in the sheet's own scroll. */
	.listed {
		flex-direction: column;
		gap: 0;
	}

	.listed li {
		display: block;
	}

	.listed :global(.row) {
		--crop: var(--touch-target);
		display: flex;
		align-items: center;
		gap: var(--space-3);
		inline-size: 100%;
		padding-block: var(--space-1);
	}

	.listed img {
		flex: none;
		block-size: var(--crop);
		border-radius: var(--radius-md);
	}

	.said {
		display: flex;
		flex: 1;
		flex-direction: column;
		min-inline-size: 0;
	}

	.called {
		font: var(--text-body);
		overflow-wrap: anywhere;
	}

	li {
		flex: none;
		display: flex;
	}

	li > .card {
		flex: 1;
	}

	/*
	 * A grid of two columns, crop and name, the press spanning both and the name's column laid over
	 * it, so the name can be a link. The box from `Panel`'s tokens, which has no zero-inset state.
	 */
	.card {
		--crop: 4rem;
		position: relative;
		display: grid;
		grid-template-columns: var(--crop) minmax(0, 1fr);
		column-gap: var(--space-2);
		border: 1px solid transparent;
		border-radius: var(--radius-md);
		background: var(--sift-card);
	}

	/* The press IS the card; `:global` for `Pressable`. */
	.card :global(.whole) {
		grid-column: 1 / -1;
		grid-row: 1;
		min-inline-size: 0;
		display: flex;
		align-items: stretch;
	}

	/* Over the press; it takes no pointer itself. */
	.beside {
		grid-column: 2;
		grid-row: 1;
		position: relative;
		pointer-events: none;
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-inline-size: 0;
		padding-block-start: var(--space-1);
		padding-block-end: var(--space-1);
		padding-inline-end: var(--space-2);
	}

	/* The verbs' room, from `--control-height-sm` and `--verbs`, never a number written here. */
	.acting .beside {
		padding-block-end: calc(var(--control-height-sm) + var(--space-1));
		min-inline-size: calc(
			var(--verbs) * var(--control-height-sm) + (var(--verbs) - 1) * var(--space-1) + var(--apart) *
				var(--space-3)
		);
	}

	.doings {
		position: absolute;
		inset-block-end: var(--space-1);
		inset-inline-end: var(--space-2);
		display: flex;
		align-items: center;
		gap: var(--space-1);
	}

	.apart {
		display: flex;
		align-items: center;
		gap: var(--space-1);
		margin-inline-start: var(--space-3);
	}

	.apart.alone {
		margin-inline-start: 0;
	}

	/* The card's corner on the two shared edges; `object-fit: cover`, the height stretched. */
	img {
		inline-size: var(--crop);
		align-self: stretch;
		border-start-start-radius: var(--radius-md);
		border-end-start-radius: var(--radius-md);
		object-fit: cover;
		background: var(--sift-surface-3);
	}

	/* Wraps: a mark on the name's line would widen the card past the strip. */
	.naming {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	.who {
		font: var(--text-micro);
		line-height: 1.2;
		overflow-wrap: anywhere;
	}

	.goes {
		pointer-events: auto;
		color: inherit;
		text-decoration: none;
		border-radius: var(--radius-sm);
	}

	.goes:hover,
	.goes:focus-visible {
		text-decoration: underline;
	}

	.goes:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.again {
		margin: var(--space-3) 0 var(--space-5);
	}

	.again :global(.tick) {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		inline-size: 100%;
		padding: var(--space-2) var(--space-3);
		text-align: start;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.when {
		font: var(--text-micro);
		color: var(--sift-ink-3);
		font-variant-numeric: tabular-nums;
	}

	.turned {
		display: inline-flex;
		color: var(--sift-ink-3);
		pointer-events: auto;
	}
</style>
