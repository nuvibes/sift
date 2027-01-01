<script>
  // Rule tests for frontend.yml. Not a component.
  export let asset;
  export let description;
</script>

<!-- ruleid: sift-no-svelte-html-directive -->
<h1>{@html asset.title}</h1>

<!-- ruleid: sift-no-svelte-html-directive -->
<div class="description">{@html description}</div>

<!-- ok: sift-no-svelte-html-directive -->
<h1>{asset.title}</h1>

<!-- ok: sift-no-svelte-html-directive -->
<div class="description">{description}</div>

<!-- ok: sift-no-svelte-html-directive -->
<img src={asset.thumbnail_url} alt={asset.title} />

<script>
  // ruleid: sift-no-afternavigate-in-a-layout
  import { afterNavigate } from '$app/navigation';
  // ok: sift-no-afternavigate-in-a-layout
  import { goto } from '$app/navigation';

  // ruleid: sift-no-fetch-outside-the-client
  const bytes = await fetch(picture);
  // ruleid: sift-no-fetch-outside-the-client
  const held = window.fetch(picture);
  // ruleid: sift-no-fetch-outside-the-client
  void (made ?? fetch('data:image/png;base64,AA=='));
  // ruleid: sift-no-fetch-outside-the-client
  fetch(picture).then(draw);
  // ok: sift-no-fetch-outside-the-client
  const answer = await api.get('/assets');
  // ok: sift-no-fetch-outside-the-client
  await run.fetch(offset, limit);
</script>
