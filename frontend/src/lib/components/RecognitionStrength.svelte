<script lang="ts" module>
	export function startersSay(boxes: readonly string[]): string {
		return `Found using the starter pictures from ${boxes.length > 0 ? boxes.join(' and ') : 'a stash-box'}.`;
	}
</script>

<script lang="ts">
	import {
		recognitionOf,
		referenceVerdict,
		type ReferenceStrengths,
		type Strength
	} from '$lib/people/faces.svelte';
	import { untrack } from 'svelte';
	import type { components } from '$lib/api/schema';
	import { primedOr, readingAbout } from '$lib/entity/subject.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Meter from '$lib/components/common/Meter.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import Icon from '$lib/components/Icon.svelte';

	interface Props {
		personId: string;
		name?: string | null;
		refresh?: number;
		strengths?: ReferenceStrengths | null;
		onstarters?: (boxes: readonly string[] | null) => void;
	}

	let { personId, name = null, refresh = 0, strengths = null, onstarters }: Props = $props();

	type Basis = components['schemas']['StrengthBasis'];
	type Reading = Strength & { rate?: number | null; basis?: Basis };
	type Wall = ReferenceStrengths & {
		rates?: Record<string, number>;
		basis?: Record<string, Basis>;
	};

	const handed = $derived(strengths !== null);

	const reading = readingAbout<Reading | null>(
		() => personId,
		async (id) => (handed ? null : await primedOr('recognition', id, () => recognitionOf(id))),
		null,
		() => refresh
	);
	const wall = $derived(strengths as Wall | null);
	const fromWall = $derived<Reading | null>(
		wall === null
			? null
			: {
					references: wall.people[personId] ?? 0,
					starters: 0,
					starters_from: [],
					starters_retired: 0,
					target: wall.target,
					floor: wall.floor,
					strong: wall.strong,
					rate: wall.rates?.[personId] ?? null,
					basis: wall.basis?.[personId],
					fraction: wall.rates?.[personId] ?? 0,
					verdict: referenceVerdict(personId, wall)
				}
	);
	const strength = $derived(fromWall ?? reading.value);

	$effect(() => {
		const now = strength;
		const boxes = now && (now.starters ?? 0) > 0 ? (now.starters_from ?? []) : null;
		untrack(() => onstarters?.(boxes));
	});

	function wordsFor(first: string): Record<string, string> {
		return {
			none: `Sift can't recognize ${first} yet`,
			few: `Sift needs a few more faces of ${first}`,
			unseen: `Sift hasn't found ${first} in your files yet`,
			weak: `Sift can't reliably recognize ${first} yet`,
			fair: `Sift can recognize ${first} fairly well`,
			good: `Sift recognizes ${first} well`,
			strong: `Sift reliably recognizes ${first}`
		};
	}
	const first = $derived(name?.trim().split(/\s+/)[0] || 'the person');
	const WORDS = $derived(wordsFor(first));

	function many(count: number, one: string, more: string): string {
		return `${counted(count)} ${count === 1 ? one : more}`;
	}

	function basisOf(now: Reading): string {
		const basis = now.basis;
		if (!basis) return `From ${many(now.references, 'picture', 'pictures')}.`;
		const parts = [
			basis.imported > 0
				? many(basis.imported, 'imported fingerprint', 'imported fingerprints')
				: '',
			basis.confirmed > 0 ? many(basis.confirmed, 'face you confirmed', 'faces you confirmed') : '',
			basis.learned > 0 ? many(basis.learned, 'face Sift recognized', 'faces Sift recognized') : ''
		].filter(Boolean);
		const said =
			parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts.at(-1)}` : parts[0];
		const turned =
			basis.turned > 0
				? ` ${many(basis.turned, 'face', 'faces')} turned too far from the camera, so Sift doesn't use ${basis.turned === 1 ? 'it' : 'them'} to recognize ${first}.`
				: '';
		return `From ${said ?? many(now.references, 'picture', 'pictures')}.${turned}`;
	}

	const MEANS = $derived(`How reliably Sift can recognize ${first}`);

	function rateSaid(now: Reading): string {
		const floor = `Sift shows this after it has ${many(now.floor, 'picture', 'pictures')} of ${first}.`;
		if (now.rate === null || now.rate === undefined) return floor;
		return `${Math.round(now.rate * 100)}% of the faces Sift named as ${first} were correct, based on your answers. ${floor}`;
	}
</script>

{#if strength && strength.strong > 0 && !(strength.verdict === 'none' && strength.references === 0)}
	<div class="block">
		<Hint heading={MEANS} sentence={rateSaid(strength)} stretch>
			<Meter value={strength.rate ?? 0} max={1} label={MEANS}>
				{#snippet fill(fraction)}
					<div
						class="spectrum"
						data-band={strength.verdict}
						style:clip-path={`inset(0 ${(1 - fraction) * 100}% 0 0)`}
					></div>
				{/snippet}
			</Meter>
		</Hint>
		<div class="said">
			<p class="count" data-band={strength.verdict}>
				<Icon name="person_check" size={16} /><span class="words">
					{WORDS[strength.verdict] ?? WORDS.none}
				</span>
			</p>
			<p class="basis">{basisOf(strength)}</p>
		</div>
	</div>
{/if}

<style>
	.block {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.said {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.spectrum {
		--band-orange: color-mix(in oklch, var(--sift-bad-text), var(--sift-warn));
		block-size: 100%;
		border-radius: var(--radius-full);
		background: linear-gradient(90deg, var(--sift-bad-text), var(--band-orange));
		transition: clip-path var(--dur-base) var(--ease);
	}

	.spectrum[data-band='fair'] {
		background: linear-gradient(90deg, var(--band-orange), var(--sift-warn));
	}

	.spectrum[data-band='good'] {
		background: linear-gradient(90deg, var(--sift-warn), var(--sift-ok));
	}

	.spectrum[data-band='strong'] {
		background: linear-gradient(
			90deg,
			color-mix(in oklch, var(--sift-ok) 72%, var(--sift-ok-bg)),
			var(--sift-ok)
		);
	}

	.count {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.count {
		display: flex;
		align-items: center;
		gap: var(--space-1);
	}

	.words {
		min-inline-size: 0;
	}

	.basis {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.count {
		--band-orange: color-mix(in oklch, var(--sift-bad-text), var(--sift-warn));
	}

	.count > :global(.icon) {
		color: var(--sift-ink-3);
	}

	.count[data-band='fair'] > :global(.icon) {
		color: var(--band-orange);
	}

	.count[data-band='good'] > :global(.icon) {
		color: var(--sift-warn);
	}

	.count[data-band='strong'] > :global(.icon) {
		color: var(--sift-ok);
	}
</style>
