<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import Button from '$lib/components/common/Button.svelte';
	import Checkbox from '$lib/components/common/Checkbox.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import FaceMark from '$lib/components/common/FaceMark.svelte';
	import Fold from '$lib/components/common/Fold.svelte';
	import PickDialog from '$lib/components/common/PickDialog.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import type { Choice } from '$lib/components/common/PickDialog.svelte';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import type { Verb } from '$lib/components/common/verbs';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { SideScroll } from '$lib/components/common/side-scroll.svelte';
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
	import Note from '$lib/components/common/Note.svelte';
	import PressSize from '$lib/components/common/PressSize.svelte';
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
		onseek?: (moment: { ms: number }) => void;
	}

	let { id, seekable = false, onseek }: Props = $props();

	let faces = $state<Sighting[]>([]);
	let looked = $state(true);
	let whyNot = $state<string | null>(null);
	let busy = $state(false);
	let confirmRemove = $state(false);
	let confirmAside = $state(false);
	let naming = $state(false);

	let stopAsking = $state(false);

	$effect(() => {
		if (session.isAdmin) void recallInterfaceState();
	});

	let aimed = $state<Sighting | null>(null);

	function verbsFor(face: Sighting): Verb[] {
		const grouped = groupOf(face);
		const person = grouped ? null : face.person_id;
		const aim = (act: () => void) => () => {
			aimed = face;
			act();
		};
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

	function askWhoThisIs(): void {
		void peopleStore.load();
		naming = true;
	}

	function turnedAway(face: Sighting): boolean {
		return face.turned === true;
	}

	const TURNED = 'Turned too far from the camera';
	const NOT_IN_A_GROUP = 'Not in a group yet. Sift groups this face the next time Identify runs.';
	const NOT_NAMED = 'Not named yet';
	const SHOW_PERSON = 'Show this Person';
	const NOT_LOOKED = "Sift hasn't checked this file for faces yet";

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

	function groupOf(face: Sighting): Sighting | null {
		return face.pile_id && face.pile_status ? face : null;
	}

	function groupHref(face: Sighting): string | null {
		const grouped = groupOf(face);
		return grouped?.pile_id ? pileHref({ id: grouped.pile_id, status: grouped.pile_status }) : null;
	}

	async function openTheGroup(face: Sighting): Promise<void> {
		const href = groupHref(face);
		if (href) await goto(href);
	}

	const searchPeople = async (typed: string) => (await peopleNamed(typed)).map(personRow);
	const personChoices = $derived(peopleStore.items.map(personRow));

	async function nameIt(chosen: Choice[]) {
		const face = aimed;
		const who = chosen[0];
		if (!face || !who || busy) return;
		busy = true;
		try {
			const done = await nameFaces([face.track_id], whoIs(who), true);
			const named = { id: done.person_id ?? who.id, name: done.person_name ?? who.name };
			if (done.skipped > 0) {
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
			toasts.show("Sift couldn't name that face", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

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
			toasts.show("Sift couldn't clear that face's name", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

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
			toasts.show("Sift couldn't discard that face", { tone: 'error' });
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
			toasts.show("Sift couldn't delete that face", { tone: 'error' });
		} finally {
			busy = false;
		}
	}

	const heldId = $derived(id);

	$effect(() => {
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

	reloadOnLibraryChange(() => reload());

	const strip = new SideScroll();

	$effect(() => strip.watch());
</script>

{#snippet picture(face: Sighting)}
	<img src={cropUrl(face)} alt="" loading="lazy" />
{/snippet}

{#snippet nameAndWhen(face: Sighting)}
	{@const grouped = groupHref(face)}
	<span class="beside">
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
				<span class="who">{face.person_name ?? 'No name yet'}</span>
				{@render turnedMark(face)}
			{/if}
		</span>
		{#if seekable && onseek}
			<span class="when">{formatRange(face.started_ms, face.ended_ms)}</span>
		{/if}
	</span>
{/snippet}

{#snippet turnedMark(face: Sighting)}
	{#if turnedAway(face)}
		<Tooltip label={TURNED} placement="top">
			<span class="turned"><Icon name="face_left" size={14} label={TURNED} /></span>
		</Tooltip>
	{/if}
{/snippet}

{#snippet verbButton(face: Sighting, verb: Verb)}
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
	<div
		class="card"
		class:acting={acts.length > 0}
		style:--verbs={acts.length}
		style:--apart={destroys.length > 0 && keeps.length > 0 ? 1 : 0}
	>
		{#if seekable && onseek}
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
			<span>Don't ask me again before I discard or delete a face</span>
		</Pressable>
	</div>
{/snippet}

{#snippet arrow(way: -1 | 1, name: 'chevron_left' | 'chevron_right', words: string)}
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
	<section class="faces unlooked" aria-label="Faces in this file">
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

	<PickDialog
		bind:open={naming}
		title="Who is this?"
		subject="Enter a name so Sift can recognize this Person in other files. This also adds the file to them."
		choices={personChoices}
		onsearch={searchPeople}
		placeholder="Who"
		createLabel="Create"
		kind="person"
		confirmLabel={() => 'Name this face'}
		onpick={(chosen: Choice[]) => void nameIt(chosen)}
		oncreate={makePerson}
	/>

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
	.faces {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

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

	ul {
		display: flex;
		flex-wrap: nowrap;
		gap: var(--space-2);
		margin: 0;
		padding: 0;
		list-style: none;
	}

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

	.card :global(.whole) {
		grid-column: 1 / -1;
		grid-row: 1;
		min-inline-size: 0;
		display: flex;
		align-items: stretch;
	}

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

	img {
		inline-size: var(--crop);
		align-self: stretch;
		border-start-start-radius: var(--radius-md);
		border-end-start-radius: var(--radius-md);
		object-fit: cover;
		background: var(--sift-surface-3);
	}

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

	.again.again :global(.tick) {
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
