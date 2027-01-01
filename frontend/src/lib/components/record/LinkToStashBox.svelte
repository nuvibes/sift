<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import { untrack } from 'svelte';
	import { exactly, onRecord } from '$lib/shell/when';
	import { api } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import Avatar from '$lib/components/common/Avatar.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Checkbox from '$lib/components/common/Checkbox.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import { FirstFewEach } from '$lib/components/common/show-more.svelte';
	import type { CheckState } from '$lib/components/common/Checkbox.svelte';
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
		values: Record<string, unknown>;
		onlinked?: () => void;
	}

	let { open = $bindable(false), subject, id, name, values, onlinked }: Props = $props();

	let term = $state(untrack(() => name));
	let answers = $state<BoxAnswer[]>([]);
	let looking = $state(false);
	let opening = 0;

	let answerSteps = $state.raw(new FirstFewEach());

	const boxes = new StashBoxes();
	boxes.follow();
	const asleep = $derived(boxes.items.filter((one) => !one.enabled));
	let asked = $state(false);
	let problem = $state<string | undefined>();

	let chosen = $state<FoundRecord | null>(null);
	let ticks = $state<Record<string, boolean>>({});
	let saving = $state(false);

	let takePicture = $state(false);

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

	// quirk: The dialog library never calls onOpenChange for a bound open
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
		void boxes.load();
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
		const to = { subject, id };
		const picture = takePicture && Boolean(from.image_url);
		saving = true;
		problem = undefined;
		try {
			const body: { keys: string[]; accounts?: Address[] } = {
				keys: rows.filter((one) => ticks[one.key]).map((one) => one.key)
			};
			if (addresses.length > 0) body.accounts = addresses.filter((_, at) => addressTicks[at]);
			await link(to.subject, to.id, from.source_id, from.remote_id);
			await api.post(`/stash-boxes/links/${to.subject}/${to.id}/${from.source_id}/take`, { body });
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
				sayOf(mine, "Sift saved the details, but couldn't download the picture.", {
					partFailure: left.failure
				});
			else if (mine === opening) open = false;
		} catch (error) {
			sayOf(mine, problemFrom(error), { failure: error });
		} finally {
			if (mine === opening) saving = false;
		}
	}

	function sayOf(
		mine: number,
		words: string,
		caught: { failure: unknown } | { partFailure: unknown }
	) {
		if (open && mine === opening) problem = words;
		else toasts.show(words, { tone: 'error', ...caught });
	}

	const everyTick = $derived([
		...rows.map((one) => Boolean(ticks[one.key])),
		...addresses.map((_, at) => Boolean(addressTicks[at]))
	]);

	const anyTicked = $derived(everyTick.some(Boolean) || takePicture);

	const takeAll = $derived<CheckState>(
		everyTick.length === 0 || !everyTick.every(Boolean)
			? everyTick.some(Boolean)
				? 'partly'
				: 'off'
			: 'on'
	);

	function takeEvery(next: CheckState) {
		const wanted = next === 'on';
		ticks = Object.fromEntries(rows.map((one) => [one.key, wanted]));
		addressTicks = addresses.map(() => wanted);
	}
</script>

<Modal
	bind:open
	title="Look up on a stash-box"
	description={chosen
		? `Select each detail you want from ${chosen.source_name}. Details you don't select don't change.`
		: 'Fill in details from a stash-box. Search by name, then choose the matching entry.'}
	sheetClass="stash-look"
>
	{#snippet children()}
		{#if !chosen}
			{#if linked.length > 0}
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
				<Empty scope="block" busy>Searching each of your stash-boxes.</Empty>
			{:else if asked}
				<ul class="answers">
					{#each answers as answer (answer.box_id)}
						<li>
							<SectionHeading band>{answer.box_name}</SectionHeading>
							{#if answer.problem}
								<Problem message={answer.problem} />
							{:else if answer.records.length === 0}
								<Empty scope="block">No matches.</Empty>
							{:else}
								{@const ranked = [
									...answer.records.filter((one) => one.every_word),
									...answer.records.filter((one) => !one.every_word)
								]}
								{@const steps = answerSteps.of(answer.box_id, () => ranked.length)}
								<ul class="found">
									{#each ranked.slice(0, steps.shown) as found (found.remote_id)}
										{@const drawn = chooserPicture(found)}
										<li>
											<Pressable feedback="wash" class="candidate" onclick={() => pick(found)}>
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
							? "wasn't searched because it's off"
							: "weren't searched because they're off"} in Settings &gt; Stash-boxes.
					</p>
				{/if}
			{/if}
		{:else}
			<p class="picked">
				You chose <strong>{chosen.name}</strong> from <strong>{chosen.source_name}</strong>.
			</p>

			{#if chosen.image_url}
				<div class="picture">
					<Checkbox
						state={takePicture ? 'on' : 'off'}
						onchange={(next) => (takePicture = next === 'on')}
						label="Also use the picture from {chosen.source_name}"
					/>
					<Avatar src={chosen.image_url} name={chosen.name} decorative />
					<span class="offer">Also use the picture from {chosen.source_name}</span>
				</div>
			{/if}

			{#if rows.length === 0 && addresses.length === 0}
				<Empty scope="block">That entry doesn't have any details Sift can use.</Empty>
			{:else}
				<div class="take-all">
					<Checkbox
						state={takeAll}
						onchange={takeEvery}
						label="Use everything from {chosen.source_name}"
					/>
					<span class="offer">Use everything from {chosen.source_name}</span>
				</div>

				<div class="heads" aria-hidden="true">
					<span class="head-name">Field</span>
					<span>Here now</span>
					<span class="head-take">Take from {chosen.source_name}</span>
				</div>
				<ul class="rows">
					{#each rows as one (one.key)}
						<li class:conflict={held(one.key)}>
							<span class="what">{one.label}</span>

							<div class="mine">
								<RecordValue kind={one.kind} value={values[one.key]} />
							</div>

							<div class="theirs">
								<Checkbox
									state={ticks[one.key] ? 'on' : 'off'}
									onchange={(next) => (ticks[one.key] = next === 'on')}
									label={held(one.key)
										? `Replace ${one.label} with ${chosen.source_name}`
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

	{#snippet footer()}
		<Problem message={problem} />

		<div class="buttons">
			{#if chosen}
				<Button type="button" onclick={() => (chosen = null)} disabled={momentary(saving)}>
					Back
				</Button>
				<Hint
					onlyWhy
					heading="Use selected details"
					sentence={anyTicked ? '' : GREYED.nothingTicked}
				>
					<Button type="button" tone="primary" busy={saving} disabled={!anyTicked} onclick={apply}>
						Use selected details
					</Button>
				</Hint>
			{:else}
				<Button type="button" onclick={() => (open = false)}>Close</Button>
			{/if}
		</div>
	{/snippet}
</Modal>

<style>
	:global(.stash-look) {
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

	.picture {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		margin-block-end: var(--space-3);
		padding-block-end: var(--space-3);
		border-block-end: 1px solid var(--sift-line);
	}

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

	.rows > li.conflict .what {
		color: var(--sift-accent-text);
	}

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
