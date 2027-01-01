<script lang="ts">
	import { faultOr } from '$lib/api/fault';
	import { counted } from '$lib/entity/entity-counts';
	import { untrack } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import Avatar from '$lib/components/common/Avatar.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import ChoiceCard from '$lib/components/common/ChoiceCard.svelte';
	import ChoiceGroup from '$lib/components/common/ChoiceGroup.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import NarrowBox from '$lib/components/common/NarrowBox.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { FirstFew, FirstFewEach } from '$lib/components/common/show-more.svelte';
	import { allNamed, thing } from '$lib/components/common/toast-pieces';
	import { imports } from '$lib/library/imports.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import {
		begunWords,
		hidesWords,
		mergeSeveral,
		problemFrom,
		weighSeveral,
		type MergeableKind,
		type MergeSubject,
		type Weighed
	} from '$lib/entity/merge.svelte';
	import { people as peopleStore, sites as siteStore } from '$lib/people/people.svelte';
	import { personRow } from '$lib/people/person-row';
	import { siteRow } from '$lib/entity/site-row';
	import { glyphOf, pickRow } from '$lib/entity/entity-picture';
	import { songs as songStore, type Song } from '$lib/entity/songs.svelte';
	import { GREYED } from '$lib/tips/greyed';
	import MovingFiles from './MovingFiles.svelte';

	const WORDS: Record<MergeableKind, { one: string; many: string; find: string }> = {
		person: { one: 'Person', many: 'People', find: 'Search People' },
		site: { one: 'Site', many: 'Sites', find: 'Search Sites' },
		song: { one: 'Song', many: 'Songs', find: 'Search Songs' }
	};

	const ANOTHER: Record<MergeableKind, { into: string; pick: string }> = {
		person: { into: 'another Person', pick: 'Choose another Person' },
		site: { into: 'another Site', pick: 'Choose another Site' },
		song: { into: 'another Song', pick: 'Choose another Song' }
	};

	function songRow(one: Song): MergeSubject {
		return { ...pickRow('song', one), files: one.item_count };
	}

	interface Props {
		ids?: string[];
		people?: MergeSubject[];
		kind?: MergeableKind;
		withButton?: boolean;
		open?: boolean;
		onmerged: (into: string) => void;
	}

	let {
		ids,
		people = [],
		kind = 'person',
		withButton = true,
		open: opened = $bindable(false),
		onmerged
	}: Props = $props();

	const words = $derived(WORDS[kind]);

	const picked = $derived(ids ?? people.map((one) => one.id));
	let subjects = $state<MergeSubject[]>([]);
	let reading = $state(false);
	let keeperPressed = $state(false);

	const several = $derived(picked.length > 1);
	const only = $derived(
		subjects[0] ?? people.find((one) => one.id === picked[0]) ?? { id: picked[0] ?? '', name: '' }
	);

	let busy = $state(false);
	let failed = $state<string | null>(null);
	let typed = $state('');
	let found = $state<MergeSubject[]>([]);
	let looked = $state(false);
	let keeping = $state('');
	let chosen = $state<MergeSubject | null>(null);
	let changing = $state(false);
	let weighed = $state<Weighed | null>(null);

	const biggestFirst = $derived(
		[...subjects].sort((one, other) => (other.files ?? 0) - (one.files ?? 0))
	);

	const into = $derived(
		several ? (biggestFirst.find((one) => one.id === keeping) ?? null) : chosen
	);

	const going = $derived(
		several ? subjects.filter((one) => one.id !== keeping) : subjects.slice(0, 1)
	);

	const others = $derived(
		going.length === 1 ? (going[0]?.name ?? '') : `the other ${going.length}`
	);

	async function candidates(prefix: string): Promise<MergeSubject[]> {
		const page =
			kind === 'site'
				? (await siteStore.choices(prefix)).items.map(siteRow)
				: kind === 'song'
					? (await songStore.choices(prefix)).items.map(songRow)
					: (await peopleStore.choices(prefix)).items.map(personRow);
		return page.filter((one) => one.id !== only.id);
	}

	function refuse(error: unknown): void {
		const message = problemFrom(error);
		failed = message;
		if (!opened && !withButton) toasts.show(message, { tone: 'error' });
	}

	$effect(() => {
		if (!opened) return;
		untrack(() => {
			failed = null;
			typed = '';
			looked = false;
			found = [];
			chosen = null;
			changing = false;
			weighed = null;
			keeping = '';
			keeperPressed = false;
			lineSteps.fewer();
			nameSteps = new FirstFewEach();
			subjects = [];
			void readPicks([...picked]);
		});
	});

	let readingFor = 0;
	async function readPicks(wanted: string[]): Promise<void> {
		const mine = ++readingFor;
		reading = true;
		try {
			const rows: MergeSubject[] =
				kind === 'site'
					? (await siteStore.several(wanted)).map((one) => ({
							...siteRow(one),
							files: one.asset_count
						}))
					: kind === 'song'
						? (await songStore.several(wanted)).map(songRow)
						: (await peopleStore.several(wanted)).map((one) => ({
								...personRow(one),
								files: one.asset_count
							}));
			if (mine !== readingFor) return;
			subjects = rows;
			if (!keeperPressed) keeping = rows.length > 1 ? (biggestFirst[0]?.id ?? '') : '';
		} catch (error) {
			if (mine !== readingFor) return;
			subjects = [];
			const which =
				wanted.length > 1
					? `One of the ${words.many} you selected`
					: `The ${words.one} you selected`;
			failed = faultOr(
				error,
				`${which} couldn't be loaded, so Sift didn't merge anything. It may have been deleted or hidden.`
			);
		} finally {
			if (mine === readingFor) reading = false;
		}
	}

	$effect(() => {
		if (!opened || several) return;
		const asked = typed.trim();
		const timer = setTimeout(
			() => {
				void candidates(asked)
					.then((answer) => {
						if (typed.trim() !== asked) return;
						found = answer;
						looked = true;
					})
					.catch((error: unknown) => {
						looked = true;
						refuse(error);
					});
			},
			asked ? 150 : 0
		);
		return () => clearTimeout(timer);
	});

	let asking = 0;
	let askedFor = '';
	$effect(() => {
		const survivor = into?.id ?? '';
		const from = going.map((one) => one.id);
		if (!opened || !survivor || from.length === 0) {
			askedFor = '';
			weighed = null;
			return;
		}
		const question = `${survivor}|${from.join(',')}`;
		if (question === askedFor) return;
		askedFor = question;
		const mine = ++asking;
		busy = true;
		void weighSeveral(kind, from, survivor)
			.then((answer) => {
				if (mine !== asking) return;
				weighed = answer;
				failed = null;
			})
			.catch((error: unknown) => {
				if (mine !== asking) return;
				weighed = null;
				refuse(error);
			})
			.finally(() => {
				if (mine === asking) busy = false;
			});
	});

	interface Line {
		id: string;
		text: string;
		names?: string[];
		beyond?: number;
		files?: number;
	}

	let nameSteps = $state.raw(new FirstFewEach());

	function facesLines(w: Weighed): Line[] {
		const lines: Line[] = [];
		const faces = w.faces_from ?? [];
		if (w.faces > 0) {
			const moves = `${w.faces === 1 ? 'face moves' : 'faces move'} too`;
			lines.push({
				id: 'faces',
				text:
					faces.length === 1
						? `${counted(w.faces)} ${moves}, from ${faces[0]?.whose ?? ''}`
						: `${counted(w.faces)} ${moves}`,
				names:
					faces.length > 1
						? faces.map((one) => `${counted(one.count)} from ${one.whose}`)
						: undefined
			});
		}
		return lines;
	}

	function filledLines(w: Weighed, survivor: string, others: string): Line[] {
		const lines: Line[] = [];
		const filled = w.filled ?? [];
		for (const one of filled)
			lines.push({
				id: `filled-${one.key}`,
				text: one.value
					? `${one.label}, missing on ${survivor}, comes from ${one.whose}: ${one.value}`
					: `${one.label}, missing on ${survivor}, comes from ${one.whose}`
			});
		if (filled.length === 0 && w.facts > 0)
			lines.push({
				id: 'facts',
				text: `${counted(w.facts)} ${w.facts === 1 ? 'field' : 'fields'} ${survivor} is missing ${w.facts === 1 ? 'comes' : 'come'} from ${others}`
			});
		return lines;
	}

	const moving = $derived.by((): Line[] => {
		const survivor = into?.name ?? '';
		if (weighed === null || !survivor) return [];
		const w = weighed;
		const lines: Line[] = [];
		const listed = (
			id: string,
			count: number,
			named: string[],
			one: (name: string) => string,
			oneBare: string,
			many: string
		) => {
			if (count <= 0) return;
			if (count === 1) {
				lines.push({ id, text: named[0] !== undefined ? one(named[0]) : oneBare });
				return;
			}
			lines.push({
				id,
				text: `${counted(count)} ${many}`,
				names: named.length > 0 ? named : undefined,
				beyond: named.length > 0 ? Math.max(0, count - named.length) : undefined
			});
		};
		if (w.files > 0)
			lines.push({
				id: 'files',
				text: `${counted(w.files)} ${w.files === 1 ? 'file moves' : 'files move'} to ${survivor}`,
				files: kind === 'site' && w.children > 0 ? undefined : w.files
			});
		const onSite = (one: { name: string; where?: string | null }) =>
			one.where ? `${one.name} on ${one.where}` : one.name;
		listed(
			'usernames',
			w.usernames,
			(w.usernames_named ?? []).map(onSite),
			(name) => `Username ${name} moves too`,
			'1 username moves too',
			'usernames move too'
		);
		listed(
			'aliases',
			w.aliases,
			(w.aliases_named ?? []).map((one) => one.name),
			(name) => `Alias ${name} moves to ${survivor}`,
			`1 alias moves to ${survivor}`,
			`aliases move to ${survivor}`
		);
		lines.push(...facesLines(w));
		listed(
			'links',
			w.links,
			(w.links_named ?? []).map((one) => one.name),
			(name) => `Link ${name} moves too`,
			'1 link moves too',
			'links move too'
		);
		listed(
			'children',
			w.children,
			(w.children_named ?? []).map((one) => one.name),
			(name) => `${name}, which belongs to ${others}, belongs to ${survivor} instead`,
			`1 Site that belongs to ${others} belongs to ${survivor} instead`,
			`Sites that belong to ${others} belong to ${survivor} instead`
		);
		lines.push(...filledLines(w, survivor, others));
		return lines;
	});

	const lineSteps = new FirstFew(() => moving.length);
	const shownLines = $derived(lineSteps.of(moving));

	const promises = $derived.by(() => {
		const survivor = into?.name ?? '';
		if (weighed === null || !survivor) return [];
		const leader = going.length === 1 ? others : `The other ${going.length}`;
		if (kind === 'song') {
			return [
				`${leader} ${going.length === 1 ? 'is' : 'are'} deleted`,
				"This doesn't delete any files",
				"You can't undo this"
			];
		}
		const hides = hidesWords(weighed);
		return [
			...(hides === null ? [] : [hides]),
			"Existing details don't change",
			`${leader} ${going.length === 1 ? 'is' : 'are'} deleted` +
				(!weighed.name_held
					? `, and the ${going.length === 1 ? 'name stays' : 'names stay'} searchable`
					: ''),
			"This doesn't delete any files",
			"You can't undo this"
		];
	});

	const title = $derived(
		several
			? `Merge ${counted(picked.length)} ${words.many}`
			: `Merge ${only.name} into ${ANOTHER[kind].into}`
	);

	const subject = $derived(
		several
			? `Merge these ${words.many} if they're the same ${words.one}. Choose which one to keep, and everything from the others moves to it.`
			: `Merge ${only.name} with another ${words.one} if they're the same. Everything from ${only.name} moves to the one you choose, and ${only.name} is deleted.`
	);

	function held(one: MergeSubject): string | undefined {
		if (one.files === undefined) return undefined;
		return one.files === 1 ? '1 file' : `${counted(one.files)} files`;
	}

	function start() {
		failed = null;
		if (picked.length === 0) return;
		opened = true;
	}

	async function go() {
		const survivor = into;
		if (survivor === null || busy) return;
		const gone = allNamed(going.map((one) => one.name));
		busy = true;
		failed = null;
		try {
			const merged = await mergeSeveral(
				kind,
				going.map((one) => one.id),
				survivor.id
			);
			opened = false;
			if (merged.job_id) await imports.look();
			const begun = begunWords(merged, imports.queue?.checking_database);
			if (begun !== null) toasts.show(begun);
			else
				toasts.show(['Merged ', ...gone, ' into ', thing(kind, survivor.id, merged.into_name)], {
					tone: 'success'
				});
			onmerged(survivor.id);
		} catch (error) {
			refuse(error);
		} finally {
			busy = false;
		}
	}
</script>

{#if withButton}
	<div class="merge">
		<Button icon="merge" onclick={start}>Merge into&hellip;</Button>
		<Problem message={opened ? null : failed} />
	</div>
{/if}

{#snippet face(one: MergeSubject)}
	{#if one.picture || kind !== 'site'}
		<span class="face">
			<Avatar
				src={one.picture?.src}
				instead={one.picture?.instead}
				mark={one.picture?.mark}
				name={one.name}
				glyph={kind === 'song' ? glyphOf('song') : undefined}
			/>
		</span>
	{:else}
		<span class="face glyph" data-glyph="site"><Icon name="public" size={16} /></span>
	{/if}
{/snippet}

<Modal bind:open={opened} {title} description={subject} insistent sheetClass="merge-sheet">
	{#snippet children()}
		<div class="decide">
			{#if several && subjects.length === 0}
				<p class="quiet">{reading ? `Reading the ${words.many}` : ''}</p>
			{:else if several}
				<ChoiceGroup
					bind:value={keeping}
					onchange={() => (keeperPressed = true)}
					label="Which one to keep"
				>
					{#each biggestFirst as one, at (one.id)}
						<ChoiceCard
							value={one.id}
							name={one.name}
							note={held(one)}
							aside={at === 0 && (one.files ?? 0) > 0 ? 'most files' : undefined}
							dense
						>
							{#snippet preview()}{@render face(one)}{/snippet}
						</ChoiceCard>
					{/each}
				</ChoiceGroup>
			{:else if chosen !== null && !changing}
				{@const kept = chosen}
				<ChoiceGroup value={kept.id} label="Which one to keep" layout="column">
					<ChoiceCard value={kept.id} name={kept.name} note={held(kept)} dense>
						{#snippet preview()}{@render face(kept)}{/snippet}
					</ChoiceCard>
				</ChoiceGroup>
				<div class="again">
					<Button tone="quiet" onclick={() => (changing = true)}>
						{ANOTHER[kind].pick}
					</Button>
				</div>
			{:else}
				<NarrowBox bind:value={typed} label={words.find} placeholder={words.find} />
				{#if found.length === 0}
					<p class="quiet">
						{!looked
							? `Reading the ${words.many}`
							: typed.trim()
								? `No matching ${words.many}.`
								: `You don't have any other ${words.many}.`}
					</p>
				{:else}
					<ChoiceGroup
						bind:value={keeping}
						onchange={(id) => {
							chosen = found.find((one) => one.id === id) ?? null;
							changing = false;
						}}
						label="Which one to keep"
						layout="column"
					>
						{#each found as one (one.id)}
							<ChoiceCard value={one.id} name={one.name} note={held(one)} dense>
								{#snippet preview()}{@render face(one)}{/snippet}
							</ChoiceCard>
						{/each}
					</ChoiceGroup>
				{/if}
			{/if}
		</div>

		<div class="comes-to">
			{#if into === null}
				<p class="quiet">
					Choose which {words.one} to keep to see what moves.
				</p>
			{:else if weighed === null && busy}
				<p class="quiet">Checking what moves</p>
			{:else if weighed !== null}
				<ul class="lines">
					{#each shownLines as line (line.id)}
						{@const names = line.names ?? []}
						{@const steps = nameSteps.of(line.id, () => names.length)}
						{@const shown = names.slice(0, steps.shown)}
						{@const beyond = line.beyond ?? 0}
						<li>
							{line.text}{#if shown.length > 0}: {shown.join(', ')}{/if}
							{#if beyond > 0 && shown.length === names.length}
								and {counted(beyond)} more
							{/if}
							<ShowMore of={steps} noun="names" />
							{#if line.files !== undefined}
								{#key going}
									<MovingFiles {kind} ids={going.map((one) => one.id)} total={line.files} />
								{/key}
							{/if}
						</li>
					{/each}
				</ul>
				<ShowMore of={lineSteps} />
				<ul class="lines">
					{#each promises as line (line)}
						<li class="quiet">{line}</li>
					{/each}
				</ul>
			{/if}
			<Problem message={failed} />
		</div>
	{/snippet}

	{#snippet footer({ Cancel })}
		<div class="buttons">
			<Cancel class="cancel">Cancel</Cancel>
			<Hint onlyWhy heading="Merge" sentence={into ? '' : GREYED.noKeeper}>
				<Button
					tone="danger"
					disabled={into === null || weighed === null}
					busy={busy && weighed !== null}
					onclick={() => void go()}
				>
					{into === null ? 'Merge' : `Merge into ${into.name}`}
				</Button>
			</Hint>
		</div>
	{/snippet}
</Modal>

<style>
	.merge {
		display: flex;
		flex-direction: column;
		align-items: stretch;
		gap: var(--space-1);
	}

	.decide,
	.comes-to {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.comes-to {
		margin-block-start: var(--space-4);
	}

	.lines {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.again {
		display: flex;
		justify-content: flex-end;
	}

	.face {
		display: block;
		flex: none;
		inline-size: var(--space-6);
		block-size: var(--space-6);
		overflow: hidden;
		border-radius: 50%;
	}

	.glyph {
		display: grid;
		place-items: center;
		color: var(--sift-ink-3);
	}
</style>
