<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	/*
	 * Look a subject up in the stash-boxes and agree field by field, from the field registry.
	 * Nothing is silently overwritten: a field Sift has starts unticked beside theirs. The ticked
	 * keys go to the server's take route, which writes from what was kept with the link.
	 */
	import { untrack } from 'svelte';
	import { exactly, onRecord } from '$lib/shell/when';
	import { api } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import {
		Avatar,
		Button,
		Checkbox,
		Empty,
		FirstFewEach,
		Modal,
		Pressable,
		Problem,
		ShowMore,
		TextInput,
		type CheckState,
		Hint
	} from '$lib/components/common';
	import RecordValue from '$lib/components/record/RecordValue.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import { fields, type FieldDescription, type RecordSubject } from '$lib/entity/records.svelte';
	import {
		forgetLink,
		keepPicture,
		link,
		linksOf,
		problemFrom,
		chooserPicture,
		refresh,
		search,
		type LinkSubject,
		type StashBoxLink
	} from '$lib/entity/enrich.svelte';
	import {
		StashBoxes,
		type BoxAnswer,
		type FoundRecord
	} from '$lib/settings-ui/stash-boxes.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { GREYED, momentary } from '$lib/tips/greyed';

	interface Props {
		open?: boolean;
		subject: LinkSubject;
		id: string;
		name: string;
		/** The left-hand side of every row. */
		values: Record<string, unknown>;
		/** Told when a link was kept, so the page can redraw the box list under the record. */
		onlinked?: () => void;
	}

	let { open = $bindable(false), subject, id, name, values, onlinked }: Props = $props();

	/* Seeded ONCE (`untrack`), re-seeded by `begin` on every open. */
	let term = $state(untrack(() => name));
	let answers = $state<BoxAnswer[]>([]);
	let looking = $state(false);
	/** Which opening an answer belongs to: the sheet is one, for whichever record it is opened on. */
	let opening = 0;

	/* Per box, a first few at a time: each answers separately. Reset with every search. */
	let answerSteps = $state.raw(new FirstFewEach());

	/* Every configured box, on or not, so the sheet can say which were NOT asked. */
	const boxes = new StashBoxes();
	boxes.follow();
	const asleep = $derived(boxes.items.filter((one) => !one.enabled));
	let asked = $state(false);
	let problem = $state<string | undefined>();

	let chosen = $state<FoundRecord | null>(null);
	let ticks = $state<Record<string, boolean>>({});
	let saving = $state(false);

	/* Their PICTURE: not a field, so its own tick, off by default. */
	let takePicture = $state(false);

	/* Forget and Ask again live here, where the link was made, not inside every record value. */
	let linked = $state<StashBoxLink[]>([]);
	let busy = $state('');

	async function reload() {
		const mine = opening;
		const answer = await linksOf(subject, id);
		if (mine === opening) linked = answer;
	}

	async function askAgain(boxId: string) {
		await overLink(boxId, () => refresh(subject, id, boxId));
	}

	async function forget(boxId: string) {
		await overLink(boxId, () => forgetLink(subject, id, boxId));
	}

	async function overLink(boxId: string, write: () => Promise<unknown>) {
		if (busy) return;
		const mine = opening;
		busy = boxId;
		problem = undefined;
		try {
			await write();
			onlinked?.();
			if (mine === opening) await reload();
		} catch (error) {
			if (mine === opening) problem = problemFrom(error);
		} finally {
			if (mine === opening) busy = '';
		}
	}

	/*
	 * Reset on OPEN (an effect on `open`: `onOpenChange` never fires for a bound open),
	 * `untrack`ed.
	 */
	$effect(() => {
		if (open) untrack(begin);
	});

	function begin() {
		opening += 1;
		looking = false;
		busy = '';
		saving = false;
		term = name;
		answers = [];
		asked = false;
		chosen = null;
		ticks = {};
		problem = undefined;
		linked = [];
		void reload();
		// Read on open, so a box switched on since shows.
		void boxes.load();
		/* And ASK immediately, with the name already in the box. */
		void look();
	}

	async function look() {
		const wanted = term.trim();
		if (!wanted || looking) return;
		const mine = opening;
		looking = true;
		problem = undefined;
		answerSteps = new FirstFewEach();
		try {
			// A record kept local is refused before its name goes anywhere (`search`).
			const answer = await search(subject, wanted, id);
			if (mine !== opening) return;
			answers = answer;
			asked = true;
		} catch (error) {
			if (mine === opening) problem = problemFrom(error);
		} finally {
			if (mine === opening) looking = false;
		}
	}

	function held(key: string): boolean {
		const one = values[key];
		if (one === null || one === undefined || one === '') return false;
		return !Array.isArray(one) || one.length > 0;
	}

	function pick(found: FoundRecord) {
		chosen = found;
		// Ticked where Sift has nothing.
		ticks = Object.fromEntries(offered(found).map((one) => [one.key, !held(one.key)]));
		addressTicks = addressesIn(found.fields[ACCOUNTS]).map((one) => !heldAddress(one));
		takePicture = false;
	}

	function offered(found: FoundRecord): FieldDescription[] {
		return fields
			.of(subject as RecordSubject)
			.filter((one) => one.editable && one.key in found.fields);
	}

	const rows = $derived(chosen ? offered(chosen) : []);

	/* Their usernames, one tick per address, each kept or dropped alone (`TakeFields.accounts`):
	   not a field anybody types, so never one of `rows`. */
	const ACCOUNTS = 'accounts';
	type Address = components['schemas']['TakenAddress'];
	let addressTicks = $state<boolean[]>([]);
	const usernames = $derived(
		chosen ? fields.of(subject as RecordSubject).find((one) => one.key === ACCOUNTS) : undefined
	);
	const addresses = $derived(chosen && usernames ? addressesIn(chosen.fields[ACCOUNTS]) : []);

	function addressesIn(value: unknown): Address[] {
		return (Array.isArray(value) ? value : []).flatMap((one) => {
			const site = String((one as Partial<Address>)?.site ?? '').trim();
			const handle = String((one as Partial<Address>)?.handle ?? '').trim();
			return site && handle ? [{ site, handle }] : [];
		});
	}

	function heldAddress(one: Address): boolean {
		return addressesIn(values[ACCOUNTS]).some(
			(had) => had.site === one.site && had.handle.toLowerCase() === one.handle.toLowerCase()
		);
	}

	/* A list MERGES, what is here first, compared without case. */
	function merged(mine: unknown, theirs: unknown): string[] {
		const text = (one: unknown) =>
			typeof one === 'string'
				? one
				: String((one as { alias?: string; url?: string; name?: string })?.alias ?? '') ||
					String((one as { url?: string })?.url ?? '') ||
					String((one as { name?: string })?.name ?? '');
		const out: string[] = [];
		for (const one of [
			...(Array.isArray(mine) ? mine : []),
			...(Array.isArray(theirs) ? theirs : [])
		]) {
			const word = text(one).trim();
			if (word && !out.some((had) => had.toLowerCase() === word.toLowerCase())) out.push(word);
		}
		return out;
	}

	function proposed(one: FieldDescription): unknown {
		const theirs = chosen?.fields[one.key];
		return isList(one) ? merged(values[one.key], theirs) : theirs;
	}

	function isList(one: FieldDescription): boolean {
		return one.kind === 'names' || one.kind === 'links';
	}

	async function apply() {
		if (!chosen || saving) return;
		const mine = opening;
		const from = chosen;
		// The record and the picture as they stand on the press: another may be open by the end.
		const to = { subject, id };
		const picture = takePicture && Boolean(from.image_url);
		saving = true;
		problem = undefined;
		try {
			/*
			 * The KEYS, never the values; sent with nothing ticked too, as a link that filled
			 * nothing.
			 */
			const body: { keys: string[]; accounts?: Address[] } = {
				keys: rows.filter((one) => ticks[one.key]).map((one) => one.key)
			};
			if (addresses.length > 0) body.accounts = addresses.filter((_, at) => addressTicks[at]);
			// The link first, so a record never carries values with no record of their source.
			await link(to.subject, to.id, from.source_id, from.remote_id);
			await api.post(`/stash-boxes/links/${to.subject}/${to.id}/${from.source_id}/take`, { body });
			/* The picture last, never allowed to undo the rest. */
			let left: { failure: unknown } | undefined;
			if (picture) {
				try {
					await keepPicture(to.subject, to.id, from.source_id);
				} catch (error) {
					left = { failure: error };
				}
			}
			onlinked?.();
			if (left)
				sayOf(mine, "The details were saved, but the picture couldn't be downloaded.", {
					partFailure: left.failure
				});
			else if (mine === opening) open = false;
		} catch (error) {
			sayOf(mine, problemFrom(error), { failure: error });
		} finally {
			if (mine === opening) saving = false;
		}
	}

	/** In the sheet while it is still the one it is about, else in a toast. */
	function sayOf(
		mine: number,
		words: string,
		caught: { failure: unknown } | { partFailure: unknown }
	) {
		if (open && mine === opening) problem = words;
		else toasts.show(words, { tone: 'error', ...caught });
	}

	/* Every tick but the picture's: each row's, then each address's. */
	const everyTick = $derived([
		...rows.map((one) => Boolean(ticks[one.key])),
		...addresses.map((_, at) => Boolean(addressTicks[at]))
	]);

	/* The picture counts as a tick. */
	const anyTicked = $derived(everyTick.some(Boolean) || takePicture);

	/* ONE BOX FOR ALL OF THEM, derived from the rows (`partly` for some), never the picture. */
	const takeAll = $derived<CheckState>(
		everyTick.length === 0 || !everyTick.every(Boolean)
			? everyTick.some(Boolean)
				? 'partly'
				: 'off'
			: 'on'
	);

	/* On means every row and address; anything else means none. */
	function takeEvery(next: CheckState) {
		const wanted = next === 'on';
		ticks = Object.fromEntries(rows.map((one) => [one.key, wanted]));
		addressTicks = addresses.map(() => wanted);
	}
</script>

<Modal
	bind:open
	title="Look up in a stash-box"
	description={chosen
		? `Tick a field to take ${chosen.source_name}'s answer for it. Anything left unticked stays` +
			' unchanged.'
		: 'Fill in details from a stash-box instead of typing them. Search by name, then choose the entry that matches.'}
	sheetClass="stash-look"
>
	{#snippet children()}
		{#if !chosen}
			{#if linked.length > 0}
				<!-- What is already agreed, first: "have I done this already". -->
				<ul class="linked" aria-label="Already linked">
					{#each linked as one (one.box_id)}
						<li>
							<span class="who">
								<span class="name">{one.box_name}</span>
								<Tooltip label={exactly(one.fetched_at)}>
									<span class="quiet">
										{one.record.name}
										{'\u00b7'} asked {onRecord(one.fetched_at, {
											inline: true
										})}
									</span>
								</Tooltip>
							</span>
							<Button type="button" busy={busy === one.box_id} onclick={() => askAgain(one.box_id)}>
								Ask again
							</Button>
							<Button
								type="button"
								tone="ghost"
								icon="close"
								disabled={momentary(busy === one.box_id)}
								onclick={() => forget(one.box_id)}
							>
								Remove
							</Button>
						</li>
					{/each}
				</ul>
			{/if}

			<form
				class="asking"
				onsubmit={(event) => {
					event.preventDefault();
					void look();
				}}
			>
				<TextInput
					value={term}
					oninput={(event) => (term = event.currentTarget.value)}
					aria-label="Name to search for"
					autocomplete="off"
				/>
				<Button type="submit" tone="primary" icon="search" busy={looking}>Search</Button>
			</form>

			{#if looking}
				<Empty scope="block" busy>Asking each switched-on stash-box in turn.</Empty>
			{:else if asked}
				<!--
				The boxes NOT asked, named under the answers, or one box looks like all of them.
				-->
				<ul class="answers">
					{#each answers as answer (answer.box_id)}
						<li>
							<SectionHeading band>{answer.box_name}</SectionHeading>
							{#if answer.problem}
								<Problem message={answer.problem} />
							{:else if answer.records.length === 0}
								<Empty scope="block">Nothing by that name.</Empty>
							{:else}
								<!--
								A first few from each box, those matching EVERY word first; the
								rest a step away, never dropped.
								-->
								{@const ranked = [
									...answer.records.filter((one) => one.every_word),
									...answer.records.filter((one) => !one.every_word)
								]}
								{@const steps = answerSteps.of(answer.box_id, () => ranked.length)}
								<ul class="found">
									{#each ranked.slice(0, steps.shown) as found (found.remote_id)}
										<!--
										The pack's logo first, the box's picture behind it
										(`chooserPicture`).
										-->
										{@const drawn = chooserPicture(found)}
										<li>
											<Pressable feedback="wash" class="candidate" onclick={() => pick(found)}>
												<!--
												A row of this file's own inside the pressable: a
												`:global` rule on it loses to the scoped one.
												-->
												<span class="row">
													<Avatar
														src={drawn.src}
														instead={drawn.instead}
														name={found.name}
														decorative
														lazy
													/>
													<span class="who">
														<span class="name">{found.name}</span>
														{#if found.disambiguation}
															<span class="quiet">{found.disambiguation}</span>
														{/if}
													</span>
													{#if found.file_count !== null}
														<span class="quiet">{counted(found.file_count)} files</span>
													{/if}
												</span>
											</Pressable>
										</li>
									{/each}
								</ul>
								<ShowMore of={steps} noun="answers" />
							{/if}
						</li>
					{/each}
				</ul>
				{#if asleep.length > 0}
					<p class="quiet skipped">
						{asleep.map((one) => one.name).join(', ')}
						{asleep.length === 1
							? "wasn't asked, because it's turned off"
							: "weren't asked, because they're turned off"} in Settings &gt; Stash-boxes.
					</p>
				{/if}
			{/if}
		{:else}
			<p class="picked">
				You chose <strong>{chosen.name}</strong> from <strong>{chosen.source_name}</strong>.
			</p>

			<!--
			Their picture, above the fields: it lands in the picture cache, never over a chosen
			cover.
			-->
			{#if chosen.image_url}
				<div class="picture">
					<Checkbox
						state={takePicture ? 'on' : 'off'}
						onchange={(next) => (takePicture = next === 'on')}
						label="Also use the picture from {chosen.source_name}"
					/>
					<Avatar src={chosen.image_url} name={chosen.name} decorative />
					<!-- Said in words, not only in the box's label. -->
					<span class="offer">Also use the picture from {chosen.source_name}</span>
				</div>
			{/if}

			{#if rows.length === 0 && addresses.length === 0}
				<Empty scope="block">That entry has no details Sift can use.</Empty>
			{:else}
				<!--
				The tick sits in the column it TAKES from, headed by the verb; the take-all box
				above the headings.
				-->
				<div class="take-all">
					<Checkbox
						state={takeAll}
						onchange={takeEvery}
						label="Take all from {chosen.source_name}"
					/>
					<span class="offer">Take all from {chosen.source_name}</span>
				</div>

				<div class="heads" aria-hidden="true">
					<span class="head-name">Field</span>
					<span>Here now</span>
					<span class="head-take">Take from {chosen.source_name}</span>
				</div>
				<ul class="rows">
					{#each rows as one (one.key)}
						<li class:conflict={held(one.key)}>
							<!-- The field's name, drawn. -->
							<span class="what">{one.label}</span>

							<div class="mine">
								<RecordValue kind={one.kind} value={values[one.key]} />
							</div>

							<!-- Their value and its tick in one cell: one decision. -->
							<div class="theirs">
								<!--
								The shared box from a boolean: only `on` is read back, so `out` is
								unreachable.
								-->
								<Checkbox
									state={ticks[one.key] ? 'on' : 'off'}
									onchange={(next) => (ticks[one.key] = next === 'on')}
									label={held(one.key)
										? `Replace ${one.label} with what ${chosen.source_name} says`
										: `Fill in ${one.label} from ${chosen.source_name}`}
								/>
								<div class="value">
									<RecordValue kind={one.kind} value={proposed(one)} />
								</div>
							</div>
						</li>
					{/each}
					{#if usernames && addresses.length > 0}
						<li>
							<span class="what">{usernames.label}</span>
							<ul class="mine addresses">
								{#each addressesIn(values[ACCOUNTS]) as one (`${one.site}\n${one.handle}`)}
									<li>{one.handle} <span class="site">{one.site}</span></li>
								{/each}
							</ul>
							<ul class="addresses">
								{#each addresses as one, at (`${one.site}\n${one.handle}`)}
									<li class="theirs">
										<Checkbox
											state={addressTicks[at] ? 'on' : 'off'}
											onchange={(next) => (addressTicks[at] = next === 'on')}
											label="Add {one.handle} on {one.site} from {chosen.source_name}"
										/>
										<span class="value">{one.handle} <span class="site">{one.site}</span></span>
									</li>
								{/each}
							</ul>
						</li>
					{/if}
				</ul>
			{/if}
		{/if}
	{/snippet}

	<!-- Out of the scroll, so what to press next stays put. -->
	{#snippet footer()}
		<Problem message={problem} />

		<div class="buttons">
			{#if chosen}
				<Button type="button" onclick={() => (chosen = null)} disabled={momentary(saving)}>
					Back
				</Button>
				<Hint
					onlyWhy
					heading="Take what is ticked"
					sentence={anyTicked ? '' : GREYED.nothingTicked}
				>
					<Button type="button" tone="primary" busy={saving} disabled={!anyTicked} onclick={apply}>
						Take what is ticked
					</Button>
				</Hint>
			{:else}
				<Button type="button" onclick={() => (open = false)}>Close</Button>
			{/if}
		</div>
	{/snippet}
</Modal>

<style>
	/* Wider, for two values side by side; the height is the shared sheet's. */
	:global(.stash-look) {
		/* The width only; `.sheet` clamps it (app.css). */
		--sheet-inline: 46rem;
	}

	.linked {
		list-style: none;
		margin: var(--space-4) 0 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.linked li {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		padding: var(--space-2);
		border: 1px solid var(--sift-line);
		border-radius: var(--radius-md);
	}

	.linked .who {
		display: flex;
		flex-direction: column;
		flex: 1;
		min-inline-size: 0;
	}

	.asking {
		display: flex;
		gap: var(--space-2);
		margin-block: var(--space-4) var(--space-3);
	}

	.asking :global(.text-input) {
		flex: 1;
		min-inline-size: 0;
	}

	/* The picture offer, set apart from the field rows. */
	.picture {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		margin-block-end: var(--space-3);
		padding-block-end: var(--space-3);
		border-block-end: 1px solid var(--sift-line);
	}

	/* `Avatar` takes whatever it is given. */
	.picture :global(.avatar) {
		flex: none;
		inline-size: var(--answer-picture);
		border-radius: var(--radius-sm);
	}

	.offer {
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.take-all {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		margin-block-end: var(--space-2);
	}

	.skipped {
		margin-block-start: var(--space-3);
		padding-block-start: var(--space-3);
		border-block-start: 1px solid var(--sift-line);
	}

	.answers,
	.found,
	.rows,
	.addresses {
		list-style: none;
		margin: 0;
		padding: 0;
	}

	.answers > li + li {
		margin-block-start: var(--space-4);
	}

	.answers > li {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.found > li + li {
		margin-block-start: var(--space-1);
	}

	/* `:global` inside a scoped parent: the pressable's own rule is two classes. */
	.found :global(.candidate) {
		inline-size: 100%;
		padding: var(--space-2);
		text-align: start;
	}

	.row {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		inline-size: 100%;
	}

	/*
	 * Big enough to tell two people apart, `flex: none`; `Avatar` would otherwise fill the sheet.
	 */
	.row :global(.avatar) {
		flex: none;
		inline-size: var(--answer-picture);
		border-radius: var(--radius-sm);
	}

	.who {
		display: flex;
		flex-direction: column;
		flex: 1;
		min-inline-size: 0;
	}

	.name {
		font: var(--text-body);
		color: var(--sift-ink);
	}

	.picked {
		margin: var(--space-4) 0 var(--space-3);
		font: var(--text-body);
		color: var(--sift-ink-2);
	}

	.rows > li {
		padding: var(--space-3) 0;
		border-block-start: 1px solid var(--sift-line);
	}

	/* Both sides have something: ticking throws one away. */
	.rows > li.conflict .what {
		color: var(--sift-accent-text);
	}

	/* One grid for headings and rows, through one custom property. */
	.heads,
	.rows > li {
		display: grid;
		grid-template-columns: minmax(7rem, 1fr) minmax(8rem, 1.2fr) minmax(10rem, 1.4fr);
		gap: var(--space-3);
		align-items: start;
	}

	.heads {
		padding-block-end: var(--space-2);
		font: var(--text-micro);
		color: var(--sift-ink-3);
	}

	/* The only heading that describes an ACTION. */
	.head-take {
		color: var(--sift-ink-2);
	}

	.head-name {
		color: var(--sift-ink-3);
	}

	.what {
		display: block;
		font: var(--text-label);
		color: var(--sift-ink-2);
	}

	.mine {
		color: var(--sift-ink-3);
	}

	.theirs {
		display: flex;
		align-items: start;
		gap: var(--space-2);
	}

	.theirs .value {
		min-inline-size: 0;
		flex: 1;
	}

	.addresses {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.site {
		color: var(--sift-ink-3);
		font: var(--text-micro);
	}

	.buttons {
		margin-block-start: var(--space-5);
	}
</style>
