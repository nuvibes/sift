<script lang="ts">
	import { untrack } from 'svelte';
	import { refusedMark } from '$lib/swap/refused';
	import { page as address } from '$app/state';
	import { WallWords, wordsIn } from '$lib/components/shell/wall-words';

	import { anchorIn, forgetAnchor, rememberAnchor } from '$lib/grid/anchor';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { goto } from '$app/navigation';
	import Button from '$lib/components/common/Button.svelte';
	import Chip from '$lib/components/common/Chip.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import { Selection } from '$lib/components/common/selection.svelte';
	import { TileGesture } from '$lib/components/common/tile-gesture.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import LetterIndex from '$lib/components/entity/LetterIndex.svelte';
	import { saveProblem } from '$lib/entity/records.svelte';
	import { firstOfLetter, isNameOrder } from '$lib/entity/first-of-letter';
	import { dropTarget } from '$lib/components/common/drag-assign.svelte';
	import EntityCard from '$lib/components/entity/EntityCard.svelte';
	import EntityWallFlows from '$lib/components/entity/EntityWallFlows.svelte';
	import { WallVerbs } from '$lib/components/entity/wall-verbs.svelte';
	import { menuVerbs } from '$lib/components/common/verbs';
	import { entityVerbs } from '$lib/components/entity/verbs';
	import { enrichBoxes, loadEnrichBoxes } from '$lib/entity/enrichment.svelte';
	import { fetchOnto } from '$lib/library/aimed-drop.svelte';
	import { personRow } from '$lib/people/person-row';
	import { nearNames } from './near-names';
	import EntityGrid from '$lib/components/entity/EntityGrid.svelte';
	import { WallLook } from '$lib/components/entity/wall-look.svelte';
	import WallControls from '$lib/components/entity/WallControls.svelte';
	import { filesSized, sizeOf } from '$lib/entity/entity-counts';
	import { cardCells } from '$lib/components/entity/entity-counts';
	import EntitySelectionBar from '$lib/components/entity/EntitySelectionBar.svelte';
	import { screenBar } from '$lib/components/shell/screen-bar.svelte';
	import { facetParams } from '$lib/components/shell/facet-labels';
	import { ENTITY_OPINION_SORTS, UNIVERSAL_SORTS } from '$lib/grid/sort-state.svelte';
	import {
		people,
		PEOPLE_PER_PAGE,
		PeopleSearch,
		type EntitySort,
		type Person
	} from '$lib/people/people.svelte';
	import Pager from '$lib/components/common/Pager.svelte';
	import { CardPaging } from '$lib/grid/cards.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { announceDropped } from '$lib/library/bulk';
	import { addedFiles, staysPut } from '$lib/library/files-added';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import { ApiError } from '$lib/api/client';

	const selection = new Selection();
	const gesture = new TileGesture(selection, () =>
		shown.filter((person) => !person.locked).map((person) => person.id)
	);

	function letGo(event: KeyboardEvent) {
		if (gesture.undoKeys(event)) {
			event.preventDefault();
			event.stopPropagation();
			return;
		}
		if (event.key === 'Escape' && gesture.escaped(event)) event.stopPropagation();
	}

	$effect(() => {
		const here = new Set(shown.map((person) => person.id));
		untrack(() => selection.retain([...here]));
	});

	let term = $state('');
	const typedSearch = new PeopleSearch((wanted) => people.matchingAnywhere(wanted, narrowedBy));
	const searched = $derived(typedSearch.searched);
	const matches = $derived(typedSearch.matches);
	let aliasTarget = $state<Person | null>(null);

	async function narrow(typed: string) {
		try {
			if (await typedSearch.run(typed)) aliasTarget = null;
		} catch (error) {
			toasts.show(saveProblem(error, "Sift couldn't run that search"), {
				tone: 'error',
				failure: error
			});
		}
	}

	const addressWords = $derived(wordsIn(address.url));
	const words = new WallWords();

	$effect(() => {
		const arrived = addressWords;
		untrack(() => {
			if (!words.echoed(arrived)) term = arrived;
			void narrow(arrived);
		});
	});

	const paging = new CardPaging(PEOPLE_PER_PAGE, 'wall.people', true);
	paging.rested = (position) =>
		rememberAnchor(address.url, path, people.items[position - paging.offset]?.id, position);

	let askedKey = '';
	let askedNarrowing = '';

	const narrowedBy = $derived(facetParams('person', address.url.searchParams));
	const narrowedKey = $derived(JSON.stringify(narrowedBy));

	$effect(() => {
		void narrowedKey;
		untrack(() => void typedSearch.again());
	});

	const path = address.url.pathname;

	let arriving = true;

	$effect(() => {
		const wanted = paging.offset;
		const size = paging.size;
		const narrowing = narrowedKey;
		const stale = !people.loaded;
		untrack(() => {
			if (arriving) {
				arriving = false;
				paging.arrive(anchorIn(address.url));
			}
			const narrowed = askedNarrowing !== narrowing;
			if (narrowed && askedNarrowing !== '') {
				paging.forget();
				if (paging.offset !== 0) {
					askedNarrowing = narrowing;
					paging.offset = 0;
					return;
				}
			}
			const key = `${paging.offset}|${size}|${narrowing}|${paging.anchor}`;
			if (!stale && key === askedKey) return;
			askedKey = key;
			askedNarrowing = narrowing;
			void wanted;
			void people.fill(paging, people.sort, narrowedBy).then(() => {
				if (paging.joins) return;
				rememberAnchor(address.url, path, people.items[0]?.id, paging.offset);
			});
		});
	});

	$effect(() => {
		void matches;
		untrack(() => {
			paging.offset = 0;
			forgetAnchor(address.url, path);
		});
	});

	const shown = $derived(matches ?? people.items);

	const look = new WallLook('people', 'rows');

	const lettered = $derived(
		phoneWidth.yes && matches === null && isNameOrder(people.sort) ? people.sort : null
	);

	async function jumpTo(letter: string) {
		if (lettered === null) return;
		try {
			const at = await firstOfLetter('/people', narrowedBy, lettered, letter);
			paging.goTo(at ?? people.total - 1, people.total);
		} catch (error) {
			toasts.show(saveProblem(error, "Sift couldn't load the people"), {
				tone: 'error',
				failure: error
			});
		}
	}

	const mine = Symbol('people-wall');

	$effect(() => {
		screenBar.publish(mine, {
			filterable: true,
			subject: 'person',
			count: people.loaded ? people.total : undefined,
			resizable: true,
			playable: 'Open a Person to play their files',
			sorts: look.offered([...UNIVERSAL_SORTS, ...ENTITY_OPINION_SORTS]),
			sort: people.sort,
			onSort: (next) => {
				if (look.took(next)) return;
				turnTo(next);
			}
		});
	});

	$effect(() => () => screenBar.release(mine));

	function turnTo(next: EntitySort) {
		people.sort = next;
		paging.forget();
		if (paging.offset !== 0) paging.offset = 0;
		else void people.fill(paging, next);
	}

	const addPerson = () => void goto('/people/new');

	const nobodyYet = $derived(
		session.isAdmin && matches === null && people.loaded && !people.failed && people.total === 0
	);

	const candidates = $derived(term.trim() ? nearNames(people.items, term) : []);

	const askingAlias = $derived(
		matches?.length === 0 && session.isAdmin && (aliasTarget !== null || candidates.length > 0)
	);

	async function search(event: SubmitEvent) {
		event.preventDefault();
		if (!words.write(address.url, term)) await narrow(term);
	}

	async function addAsAlias(person: Person) {
		try {
			await people.addAlias(person.id, searched);
			toasts.show([`"${searched}" now finds `, thing('person', person.id, person.name)], {
				tone: 'success'
			});
			typedSearch.matches = (await people.resolve(searched)).people;
			aliasTarget = null;
		} catch (error) {
			const message =
				error instanceof ApiError && error.status === 409
					? `${person.name} already has that name.`
					: saveProblem(error, "Sift couldn't add that name.");
			toasts.show(message, { tone: 'error', failure: error });
		}
	}

	async function assignDropped(assetIds: string[], personId: string) {
		const person = people.byId(personId);
		const named = person ? thing('person', personId, person.name) : 'this Person';
		try {
			const done = await people.assign(assetIds, [personId]);
			announceDropped(done, assetIds.length, {
				added: ['Added ', addedFiles(done), ' to ', named, staysPut(done)],
				already: ['Already on ', named]
			});
		} catch (error) {
			toasts.show(saveProblem(error, "Sift couldn't add those files"), {
				tone: 'error',
				failure: error
			});
		}
	}

	async function heart(person: Person, favorite: boolean) {
		try {
			await people.setFavorite(person.id, favorite);
		} catch (error) {
			toasts.show(saveProblem(error, "Sift couldn't save your favorite"), {
				tone: 'error',
				failure: error
			});
		}
	}

	async function rate(person: Person, rating: number | null) {
		try {
			await people.setRating(person.id, rating);
		} catch (error) {
			toasts.show(saveProblem(error, "Sift couldn't save your rating"), {
				tone: 'error',
				failure: error
			});
		}
	}

	function detailFor(person: Person): string {
		return filesSized(person.asset_count, sizeOf(person));
	}

	$effect(() => {
		if (session.isAdmin) loadEnrichBoxes();
	});

	const verbs = new WallVerbs({
		kind: () => 'person',
		rows: () =>
			shown.map((person) => ({
				id: person.id,
				name: person.name,
				count: person.asset_count,
				favorite: person.favorite,
				hidden: person.vault,
				rating: person.rating,
				pinned: person.pinned,
				picture: personRow(person).picture
			})),
		changed: () => reread(),
		clear: () => selection.clear(),
		pins: true
	});

	function targetIds(id: string): string[] {
		return selection.has(id) ? selection.ordered(shown.map((person) => person.id)) : [id];
	}

	const pickedIds = $derived(selection.ordered(shown.map((person) => person.id)));

	const enrichment = verbs.enrichment('person');

	function reread() {
		void people.fill(paging);
		void typedSearch.again();
	}

	reloadOnLibraryChange(reread);
</script>

<svelte:head><title>People</title></svelte:head>

{#snippet addSomebody()}
	<Button icon="add" onclick={addPerson}>Add Person</Button>
{/snippet}

<EntityGrid
	rows={look.rows}
	icon="person"
	title="People"
	drawn={shown.length}
	total={matches !== null ? shown.length : people.total}
	loading={people.loading}
	failed={people.failed ? "Sift couldn't load the people." : null}
	failure={people.failure}
	empty={matches !== null
		? `No matches for "${searched}".`
		: session.isAdmin
			? 'Add the people in your files to see every file each of them is on. Use Add Person, then select files in Browse and add them to that Person.'
			: 'Nobody has shared a Person with you yet.'}
	emptyAction={nobodyYet ? addSomebody : undefined}
	measure={matches !== null && phoneWidth.yes ? undefined : paging.cards}
	joined={paging}
	noun="People"
	indexed={lettered !== null}
	page={paging.showing}
>
	{#snippet pager()}
		{#if matches === null}
			<Pager
				{...paging.said(shown.length)}
				total={people.total}
				loading={!people.loaded}
				noun="People"
				onfirst={() => paging.goTo(0, people.total)}
				onprevious={() => paging.step(-1, people.total)}
				onnext={() => paging.step(1, people.total)}
				onlast={() => paging.last(people.total)}
				onjump={(position) => paging.goTo(position - 1, people.total)}
			/>
		{/if}
	{/snippet}

	{#snippet controls()}
		<WallControls
			noun="Person"
			plural="People"
			bind:term
			onsettled={(typed) => words.write(address.url, typed)}
			onadd={session.isAdmin && !nobodyYet ? addPerson : undefined}
		/>
	{/snippet}

	{#each shown as person (person.id)}
		{@const target = dropTarget({
			kind: 'asset',
			targetId: person.id,
			onassign: assignDropped,
			onlink: session.isAdmin
				? (url, id) => void fetchOnto(url, 'person', id, person.name)
				: undefined
		})}
		<div
			role="listitem"
			data-drop-zone={target.zone}
			ondragenter={target.handlers.ondragenter}
			ondragover={target.handlers.ondragover}
			ondragleave={target.handlers.ondragleave}
			ondrop={target.handlers.ondrop}
		>
			<EntityCard
				row={look.rows}
				href="/people/{person.id}"
				swapAs={{ kind: 'person', id: person.id, refused: refusedMark(person) }}
				name={person.name}
				locked={person.locked}
				counts={cardCells('person', person.id, `/people/${person.id}`, person.counts)}
				selected={selection.has(person.id)}
				id={person.id}
				onpressstart={(event) => gesture.pressStart(person.id, event)}
				onpressend={() => gesture.pressEnd()}
				onclickcapture={(event) => gesture.clicked(person.id, event)}
				coverAssetId={person.cover_asset_id}
				coverUploadId={person.cover_upload_id}
				coverAtMs={person.cover_at_ms}
				coverFrame={person.cover_frame}
				coverTrackId={person.cover_track_id}
				creatorName={person.name}
				art={person.art}
				detail={detailFor(person)}
				shared={person.shared}
				restricted={person.restricted}
				guests_off={person.guests_off}
				hidden={person.vault}
				onsharing={session.isAdmin ? () => verbs.askToShare([person.id]) : undefined}
				onhidden={() => verbs.askAboutHidden(person.id)}
				favorite={person.favorite}
				rating={person.rating}
				pinned={person.pinned}
				pmvCreator={person.pmv_creator}
				dropping={target.over}
				onfavorite={(next) => heart(person, next)}
				onrate={(next) => rate(person, next)}
			>
				{#snippet menu()}
					<VerbMenuItems
						ids={targetIds(person.id)}
						subjectId={person.id}
						verbs={menuVerbs(
							entityVerbs({
								isAdmin: session.isAdmin,
								count: targetIds(person.id).length,
								showingHidden: verbs.allHidden(targetIds(person.id)),
								pinned: verbs.allPinned(targetIds(person.id)),
								favorite: verbs.allFavorite(targetIds(person.id)),
								rating: verbs.sharedRating(targetIds(person.id)),
								handlers: verbs.handlers,
								keptLocal: enrichment.allKeptLocal(targetIds(person.id)),
								keptFromSwaps: verbs.keptFromSwaps(targetIds(person.id)),
								enrichRefused: enrichment.anyRefused(targetIds(person.id)),
								...(enrichment.why(targetIds(person.id))
									? { enrichWhy: enrichment.why(targetIds(person.id)) as string }
									: {}),
								enrichBoxes: enrichBoxes()
							})
						)}
					/>
				{/snippet}
			</EntityCard>
		</div>
	{/each}
	{#snippet floating()}
		{#if lettered !== null && people.total > 0}
			<LetterIndex backwards={lettered === 'name_za'} onjump={(letter) => void jumpTo(letter)} />
		{/if}
		<EntitySelectionBar
			{selection}
			order={() => shown.map((person) => person.id)}
			noun="Person"
			plural="People"
			showingHidden={verbs.allHidden(pickedIds)}
			pinned={verbs.allPinned(pickedIds)}
			favorite={verbs.allFavorite(pickedIds)}
			rating={verbs.sharedRating(pickedIds)}
			handlers={verbs.handlers}
			enrichBoxes={enrichBoxes()}
		/>
	{/snippet}
</EntityGrid>

{#if askingAlias}
	<div class="prompt">
		<Panel corner="md">
			<div class="inside">
				{#if aliasTarget}
					<p>
						Add "{searched}" as another name for <strong>{aliasTarget.name}</strong>?
					</p>
					<div class="answer">
						<Button tone="primary" onclick={() => addAsAlias(aliasTarget!)}>
							Yes, add the name
						</Button>
						<Button onclick={() => (aliasTarget = null)}>No</Button>
					</div>
				{:else}
					<p class="hint">Is "{searched}" another name for someone in your library?</p>
					<ul class="candidates">
						{#each candidates as person (person.id)}
							<li><Chip onselect={() => (aliasTarget = person)}>{person.name}</Chip></li>
						{/each}
					</ul>
				{/if}
			</div>
		</Panel>
	</div>
{/if}

<svelte:window onkeydown={letGo} />

<EntityWallFlows {verbs} />

<style>
	.prompt {
		margin: 0 var(--space-4);
	}

	.inside {
		min-inline-size: 0;
	}

	.prompt p {
		margin: 0 0 var(--space-2);
	}

	.answer {
		display: flex;
		gap: var(--space-2);
	}

	.hint {
		color: var(--sift-ink-3);
	}

	.candidates {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
		margin: 0;
		padding: 0;
		list-style: none;
	}
</style>
