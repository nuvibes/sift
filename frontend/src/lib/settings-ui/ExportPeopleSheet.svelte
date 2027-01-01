<script lang="ts">
	import ChoiceCard from '$lib/components/common/ChoiceCard.svelte';
	import ChoiceGroup from '$lib/components/common/ChoiceGroup.svelte';
	import PickDialog from '$lib/components/common/PickDialog.svelte';
	import type { Choice } from '$lib/components/common/PickDialog.svelte';
	import type { PickChoice } from '$lib/components/common/verbs';
	import { knownPeople } from '$lib/people/faces.svelte';
	import { waitingFingerprints } from '$lib/people/fingerprint-offers';
	import { personRow } from '$lib/people/person-row';
	import { refusedMark } from '$lib/swap/refused';
	import { thinChoice } from '$lib/people/thin-fingerprints';
	import {
		exportWay,
		recallInterfaceState,
		rememberExportWay,
		type ExportWay
	} from '$lib/shell/interface-state.svelte';
	import { COPY } from './Faces.search';

	interface Props {
		onsend: (personIds: string[], entryIds: string[]) => void;
		onproblem: (message: string | null) => void;
	}

	let { onsend, onproblem }: Props = $props();

	let open = $state(false);
	let way = $state<ExportWay>('except');
	let choices = $state<PickChoice[]>([]);
	let waiting = new Set<string>();
	const sendable = $derived(choices.filter((one) => !one.refused));

	export async function choose() {
		onproblem(null);
		try {
			await recallInterfaceState();
			way = exportWay();
			const [known, held] = await Promise.all([knownPeople(''), waitingFingerprints()]);
			const people = known.items
				.filter((one) => one.id && one.faces > 0)
				.map((person) => {
					const mark = refusedMark(person);
					const row = thinChoice(personRow(person), person);
					return mark ? { ...row, refused: COPY.pack.keptOut(mark) } : row;
				});
			const entries = held.items
				.filter((one) => one.exportable)
				.map((one) => ({ id: one.entry_id, name: one.name, within: COPY.lists.waiting.name }));
			waiting = new Set(entries.map((one) => one.id));
			choices = [...people, ...entries];
			open = true;
		} catch {
			onproblem("Sift couldn't load the list of People. Try again.");
		}
	}

	async function tickedAtFirst(): Promise<Record<string, 'all'>> {
		return way === 'except'
			? Object.fromEntries(sendable.map((one) => [one.id, 'all' as const]))
			: {};
	}

	function send(ids: string[]) {
		onsend(
			ids.filter((id) => !waiting.has(id)),
			ids.filter((id) => waiting.has(id))
		);
	}

	function chooseWay(next: string) {
		way = next === 'only' ? 'only' : 'except';
		rememberExportWay(way);
	}

	function going(on: number, off: number): number {
		return way === 'except' ? sendable.length - off : on;
	}

	function sendAllBut(leftOut: Choice[]) {
		const out = new Set(leftOut.map((one) => one.id));
		const ids = sendable.filter((one) => !out.has(one.id)).map((one) => one.id);
		if (ids.length === 0) {
			onproblem(COPY.pack.nobodyLeft);
			return;
		}
		send(ids);
	}
</script>

<PickDialog
	bind:open
	title={COPY.pack.pickTitle}
	subject={COPY.pack.pickSubject(way, sendable.length)}
	{choices}
	placeholder="Type a name"
	already={tickedAtFirst}
	restart={way}
	confirmLabel={(on: number, off: number, ticked: readonly Choice[]) =>
		COPY.pack.pickConfirm(going(on, off), ticked[0]?.name)}
	onpick={(picked: Choice[]) => {
		if (way === 'only') send(picked.map((one) => one.id));
	}}
	onunpick={(leftOut: Choice[]) => {
		if (way === 'except') sendAllBut(leftOut);
	}}
>
	{#snippet head()}
		<ChoiceGroup label={COPY.pack.wayLabel} layout="column" value={way} onchange={chooseWay}>
			<ChoiceCard value="except" name={COPY.pack.ways.except} />
			<ChoiceCard value="only" name={COPY.pack.ways.only} />
		</ChoiceGroup>
	{/snippet}
</PickDialog>
