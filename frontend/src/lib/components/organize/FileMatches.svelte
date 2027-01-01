<script lang="ts">
	/* WHY NOT BITS-UI: it is a `Modal`, which is the one door to the dialog primitives. */
	import { faultOr } from '$lib/api/fault';
	import Modal from '$lib/components/common/Modal.svelte';
	import CreatesList from '$lib/components/organize/CreatesList.svelte';
	import MatchRow from '$lib/components/organize/MatchRow.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import SettingLink from '$lib/components/common/SettingLink.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import {
		answeredFor,
		apply,
		type Match,
		refuse,
		waitingFor,
		wouldCreate,
		wouldWrite,
		type Answer,
		toSettle,
		matchKey,
		type Missing,
		rowKey
	} from '$lib/entity/tagger.svelte';
	import { enrichFiles } from '$lib/entity/enrich-many.svelte';
	import { undoDecision } from '$lib/api/history';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { StashBoxes } from '$lib/settings-ui/stash-boxes.svelte';
	import { exactly } from '$lib/shell/when';
	import { GREYED } from '$lib/tips/greyed';

	interface Props {
		open?: boolean;
		assetId: string;
		onapplied?: () => void;
	}

	let { open = $bindable(false), assetId, onapplied }: Props = $props();

	let items = $state<Match[]>([]);
	let settled = $state<Match[]>([]);
	let left = $state(new Set<string>());
	let asking = $state(false);
	let busy = $state(false);
	let making = $state<Missing[]>([]);
	let answers = $state<Record<string, Record<string, Answer>>>({});
	let problem = $state<string | undefined>(undefined);
	let looked = $state(false);
	let unchanged = $state(false);

	const boxes = new StashBoxes();
	boxes.follow();

	const chosen = $derived(items.filter((one) => !left.has(matchKey(one))));

	const blocked = $derived.by(() => {
		const all = boxes.items;
		if (all.length === 0) return "You haven't added a stash-box yet.";
		const on = all.filter((one) => one.enabled);
		if (on.length === 0) return 'All of your stash-boxes are off.';
		const locked = on.filter((one) => one.has_key && !one.key_ready);
		if (locked.length === on.length) {
			return (
				`Sift couldn't look up this file, because the ${locked.length === 1 ? 'key for your stash-box' : `keys for your ${locked.length} stash-boxes`} ` +
				'locked when Sift restarted. Enter your password in Settings > Stash-boxes to unlock ' +
				`${locked.length === 1 ? 'it' : 'them'}.`
			);
		}
		if (on.every((one) => !one.has_key)) {
			return 'None of your stash-boxes that are turned on have a key.';
		}
		return null;
	});
	const creates = $derived(wouldCreate(chosen));
	const writes = $derived(wouldWrite(chosen, making));

	$effect(() => {
		void assetId;
		if (open) void begin();
	});

	let sitting = 0;

	async function begin() {
		const mine = ++sitting;
		const file = assetId;
		items = [];
		settled = [];
		left = new Set();
		making = [];
		answers = {};
		problem = undefined;
		looked = false;
		unchanged = false;
		asking = true;
		try {
			await boxes.load();
			if (mine !== sitting) return;
			const held = await waitingFor(file);
			if (mine !== sitting) return;
			if (held.matches.length > 0) {
				items = held.matches;
				return;
			}
			const done = await answeredFor(file);
			if (mine !== sitting) return;
			if (done.matches.length > 0) {
				settled = done.matches;
				return;
			}
			const refused = await enrichFiles([file], { quiet: true });
			if (mine !== sitting) return;
			if (refused) {
				problem = refused;
				return;
			}
			await look(file, mine);
		} catch (error) {
			if (mine === sitting)
				problem = faultOr(error, "Sift couldn't look up this file on your stash-boxes.");
		} finally {
			if (mine === sitting) {
				asking = false;
				looked = true;
			}
		}
	}

	async function askAgain() {
		const mine = ++sitting;
		const file = assetId;
		asking = true;
		problem = undefined;
		unchanged = false;
		try {
			const refused = await enrichFiles([file], { quiet: true, again: true });
			if (mine !== sitting) return;
			if (refused) {
				problem = refused;
				return;
			}
			await look(file, mine);
			if (mine === sitting) unchanged = items.length === 0;
		} catch (error) {
			if (mine === sitting)
				problem = faultOr(error, "Sift couldn't look up this file on your stash-boxes.");
		} finally {
			if (mine === sitting) {
				asking = false;
				looked = true;
			}
		}
	}

	function settledLine(one: Match): string {
		const done = one.state === 'refused' ? 'Discarded' : 'Applied';
		const at = one.decided_at ?? one.found_at;
		return `${one.box_name} matched ${one.record.name}. ${done} ${exactly(at)}.`;
	}

	async function look(file: string, mine: number) {
		for (let attempt = 0; attempt < 6; attempt += 1) {
			await new Promise((wake) => setTimeout(wake, 1000));
			if (mine !== sitting) return;
			const page = await waitingFor(file);
			if (mine !== sitting) return;
			if (page.matches.length > 0) {
				items = page.matches;
				return;
			}
		}
	}

	function answer_(one: Match, field: string, answer: Answer) {
		answers = {
			...answers,
			[matchKey(one)]: { ...(answers[matchKey(one)] ?? {}), [field]: answer }
		};
	}

	function toggle(one: Match) {
		const id = matchKey(one);
		const next = new Set(left);
		if (next.has(id)) next.delete(id);
		else next.add(id);
		left = next;
	}

	async function agree() {
		busy = true;
		problem = undefined;
		try {
			const done = await apply(
				chosen,
				making.filter((row) => creates.some((one) => rowKey(one) === rowKey(row))),
				toSettle(chosen, answers)
			);
			toasts.show(
				done.fields === 1
					? 'Saved one detail to the file'
					: `Saved ${done.fields} details to the file`,
				{
					tone: 'success'
				}
			);
			onapplied?.();
			open = false;
		} catch (error) {
			problem = faultOr(error, "Sift couldn't save those details. Try again.");
		} finally {
			busy = false;
		}
	}

	async function discardApplied(one: Match) {
		busy = true;
		problem = undefined;
		try {
			const done = await refuse([one]);
			const receipt = done.decision_id;
			toasts.show(`Discarded. Sift removed the details ${one.box_name} added to this file.`, {
				tone: 'info',
				action: receipt
					? {
							label: 'Undo',
							run: () => void undoDiscard(receipt)
						}
					: undefined
			});
			onapplied?.();
			await begin();
		} catch (error) {
			problem = faultOr(error, "Sift couldn't discard that match.");
		} finally {
			busy = false;
		}
	}

	async function undoDiscard(receipt: string) {
		try {
			await undoDecision(receipt);
			onapplied?.();
			if (open) await begin();
		} catch (error) {
			toasts.show("Sift couldn't undo that change", { tone: 'error', failure: error });
		}
	}

	async function decline() {
		busy = true;
		problem = undefined;
		try {
			await refuse(items);
			toasts.show("Discarded. Sift won't suggest this match again.", { tone: 'info' });
			open = false;
		} catch (error) {
			problem = faultOr(error, "Sift couldn't discard that match.");
		} finally {
			busy = false;
		}
	}
</script>

<Modal
	bind:open
	title="Stash-box matches for this file"
	description="Fill in this file's details from a stash-box that recognized it."
	sheetClass="file-matches"
>
	{#snippet children()}
		<Problem message={problem} />

		<Problem message={looked && items.length === 0 ? blocked : null}>
			{#snippet action()}
				<SettingLink section="stash-boxes">Open Stash-boxes</SettingLink>
			{/snippet}
		</Problem>

		{#if asking}
			<Empty scope="block" busy>Looking up this file on your stash-boxes.</Empty>
		{:else if items.length === 0 && settled.length > 0}
			<ul class="settled" aria-label="Already answered">
				{#each settled as one (matchKey(one))}
					<li>
						<span>{settledLine(one)}</span>
						{#if one.state === 'applied'}
							<Button tone="ghost" icon="remove" {busy} onclick={() => void discardApplied(one)}>
								Discard
							</Button>
						{/if}
					</li>
				{/each}
			</ul>
			{#if unchanged}
				<p class="again">Sift looked this file up again and didn't find anything new.</p>
			{/if}
		{:else if items.length === 0 && (blocked || problem)}

		{:else if items.length === 0}
			<Empty scope="block">
				{looked
					? 'None of your stash-boxes recognized this file. This usually means nobody has submitted it yet.'
					: "Sift hasn't looked up this file yet."}
			</Empty>
		{:else}
			<ul class="rows">
				{#each items as one (matchKey(one))}
					<MatchRow
						match={one}
						taken={!left.has(matchKey(one))}
						ontoggle={() => toggle(one)}
						answers={answers[matchKey(one)] ?? {}}
						onanswer={(field, answer) => answer_(one, field, answer)}
					/>
				{/each}
			</ul>

			{#if creates.length > 0}
				<div class="invent"><CreatesList names={creates} bind:chosen={making} /></div>
			{/if}
		{/if}
	{/snippet}

	{#snippet footer()}
		{#if items.length > 0}
			<div class="settle">
				<p class="tally">
					<strong>{writes}</strong>
					{writes === 1 ? 'field' : 'fields'} would be saved{creates.length > 0
						? `, ${making.length} of ${creates.length} new entries created`
						: ''}.
				</p>
				<div class="answers">
					<Button tone="ghost" icon="remove" {busy} onclick={() => void decline()}>Discard</Button>
					<Hint onlyWhy heading="Apply" sentence={chosen.length > 0 ? '' : GREYED.nothingSelected}>
						<Button
							tone="primary"
							{busy}
							disabled={chosen.length === 0}
							onclick={() => void agree()}
						>
							Apply
						</Button>
					</Hint>
				</div>
			</div>
		{:else if settled.length > 0 && !blocked}
			<div class="answers">
				<Button tone="secondary" busy={asking} onclick={() => void askAgain()}>
					Identify again
				</Button>
			</div>
		{/if}
	{/snippet}
</Modal>

<style>
	:global(.file-matches) {
		--sheet-inline: 46rem;
	}

	.rows {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin: var(--space-3) 0 0;
		padding: 0;
		list-style: none;
	}

	.settled {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin: var(--space-3) 0 0;
		padding: 0;
		list-style: none;
		font: var(--text-body);
		color: var(--sift-ink-2);
	}

	.settled li {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-3);
	}

	.again {
		margin: var(--space-3) 0 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.invent {
		margin-block-start: var(--space-4);
		padding-block-start: var(--space-4);
		border-block-start: 1px solid var(--sift-line);
	}

	.settle {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.tally {
		margin: 0;
		color: var(--sift-ink-2);
	}

	.answers {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-2);
	}
</style>
