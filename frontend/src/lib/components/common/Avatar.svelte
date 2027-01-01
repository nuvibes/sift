<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Avatar',
		category: 'primitive',
		role: "a person's or site's picture, or the initial that stands in for one",
		basis: 'bits-ui:Avatar',
		states: ['portrait', 'initial', 'glyph', 'missing']
	} satisfies DesignEntry;

	export type AvatarShape = 'face' | 'portrait';
</script>

<script lang="ts">
	import { Avatar } from 'bits-ui';
	import Icon from '$lib/components/Icon.svelte';
	import type { IconName } from '$lib/design/icons';
	import { whenNear } from '$lib/grid/near';
	import { pictureTurn } from '$lib/grid/pictures.svelte';

	interface Props {
		src?: string | null;
		instead?: string | null;
		name: string;
		shape?: AvatarShape;
		decorative?: boolean;
		lazy?: boolean;
		mark?: boolean;
		bare?: boolean;
		glyph?: IconName;
		onfailed?: () => void;
	}

	let {
		src,
		instead,
		name,
		shape = 'face',
		decorative = true,
		lazy = false,
		mark = false,
		bare = false,
		glyph,
		onfailed
	}: Props = $props();

	const bareMark = $derived(bare && mark && shape === 'face');

	const initial = $derived(name.trim().charAt(0).toUpperCase());

	let failed = $state(false);
	$effect(() => {
		void src;
		failed = false;
	});
	const wanted = $derived(failed ? instead : src);

	let seen = $state(false);
	const near = $derived(!lazy || seen);
	const nearing = whenNear(() => (seen = true));
	let given = $state<string | null>(null);
	let leaveTurn = () => {};
	$effect(() => {
		if (!lazy || !near || !wanted) return;
		const address = wanted;
		leaveTurn = pictureTurn(() => (given = address));
		return leaveTurn;
	});
	const showing = $derived(near && (!lazy || given === wanted) ? wanted : null);

	let heard = $state<{ at: string | null | undefined; status: string } | null>(null);
	const waiting = $derived(
		Boolean(wanted) && !(heard?.at === showing && heard?.status === 'error')
	);

	const hue = $derived(
		[...name].reduce((total, letter) => (total * 31 + letter.charCodeAt(0)) % 360, 7)
	);
</script>

{#key showing}
	<Avatar.Root
		onLoadingStatusChange={(status) => {
			heard = { at: showing, status };
			if (showing && status !== 'loading') leaveTurn();
			if (status === 'error' && !failed) onfailed?.();
			if (status === 'error' && !failed && instead) failed = true;
		}}
	>
		{#snippet child({ props })}
			<div
				{...props}
				class="avatar {shape}"
				class:mark
				class:bare={bareMark}
				style:--hue={hue}
				role={decorative ? 'presentation' : 'img'}
				{@attach near ? undefined : nearing}
			>
				{#if showing && mark && shape === 'portrait'}
					<img
						class="ground"
						src={showing}
						alt=""
						aria-hidden="true"
						loading={lazy ? 'lazy' : 'eager'}
						decoding="async"
						draggable="false"
					/>
					<span class="ground-scrim" aria-hidden="true"></span>
				{/if}
				{#if showing}
					<Avatar.Image src={showing} alt={decorative ? '' : name}>
						{#snippet child({ props: imageProps })}
							<img
								{...imageProps}
								class="picture"
								class:mark
								loading={lazy ? 'lazy' : 'eager'}
								decoding="async"
							/>
						{/snippet}
					</Avatar.Image>
				{/if}

				<Avatar.Fallback>
					{#snippet child({ props: fallbackProps })}
						<span {...fallbackProps} class="monogram" class:waiting aria-hidden="true">
							{#if glyph}
								<Icon name={glyph} />
							{:else}
								{initial}
							{/if}
						</span>
					{/snippet}
				</Avatar.Fallback>
			</div>
		{/snippet}
	</Avatar.Root>
{/key}

<style>
	.avatar {
		position: relative;
		display: block;
		overflow: hidden;
		border-radius: inherit;
		background: var(--sift-surface-3);
		container-type: inline-size;
		--tint: hsl(var(--hue) 32% 24%);
	}

	.avatar.face {
		aspect-ratio: 1;
	}

	.avatar.portrait {
		aspect-ratio: 3 / 4;
	}

	.picture {
		inline-size: 100%;
		block-size: 100%;
		object-fit: cover;
		display: block;
	}

	.picture.mark {
		object-fit: contain;
	}

	.avatar.portrait.mark {
		background: var(--tint);
	}

	.avatar.portrait.mark .ground {
		position: absolute;
		inset: calc(-2 * var(--band-blur));
		inline-size: calc(100% + 4 * var(--band-blur));
		block-size: calc(100% + 4 * var(--band-blur));
		object-fit: cover;
		object-position: center;
		filter: blur(var(--band-blur));
	}

	.avatar.portrait.mark .ground-scrim {
		position: absolute;
		inset: 0;
		background: var(--band-scrim);
	}

	.avatar.portrait .picture.mark {
		position: absolute;
		inset: 0;
		margin: auto;
		inline-size: 30cqi;
		block-size: 30cqi;
	}

	.avatar.bare {
		background: none;
		overflow: visible;
	}

	.avatar.bare .monogram {
		border-radius: inherit;
	}

	.monogram {
		position: absolute;
		inset: 0;
		display: grid;
		place-items: center;
		background: var(--tint);
		color: var(--sift-ink);
		font: var(--text-display);
		font-size: 30cqi;
		font-size-adjust: cap-height 1;
		line-height: 1;
		user-select: none;
	}

	.monogram.waiting {
		visibility: hidden;
	}

	.monogram :global(.icon) {
		font-size: 30cqi;
		font-size-adjust: none;
		inline-size: auto;
		block-size: auto;
	}
</style>
