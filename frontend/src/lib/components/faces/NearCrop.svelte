<script lang="ts">
	/*
	 * One face's crop, asked for once it nears the screen (`whenNear`); until then the element
	 * keeps the room its caller's style gives it, so nothing moves when the picture arrives.
	 */
	import { whenNear } from '$lib/grid/near';
	import { picture } from '$lib/grid/pictures.svelte';
	import { cropUrl } from '$lib/people/faces.svelte';

	interface Props {
		face: { track_id: string; art?: string | null; locked?: boolean };
	}

	let { face }: Props = $props();

	let near = $state(false);
	const nearing = whenNear(() => (near = true));
</script>

<img
	alt=""
	decoding="async"
	{@attach nearing}
	{@attach picture(() => (near ? cropUrl(face) : undefined))}
/>
