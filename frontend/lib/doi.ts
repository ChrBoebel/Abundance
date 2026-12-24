export function bareDoi(value: unknown) {
  if (typeof value !== 'string') return ''
  let doi = value.trim().replace(/^doi:\s*/i, '')
  const resolver = /^https?:\/\/(?:dx\.)?doi\.org\//i
  if (resolver.test(doi)) {
    try {
      // Cut before decoding. An encoded "?" or "#" is part of the name.
      doi = decodeURIComponent(doi.replace(resolver, '').split(/[?#]/, 1)[0])
    } catch {
      return ''
    }
  }
  if (!/^10\.\d{4,9}\/[^\s\\\p{Cc}\p{Cs}]+$/u.test(doi)) return ''
  // Preserve historical SICI suffixes containing <...> while rejecting
  // embedded resolvers and stray link tags found in actual metadata.
  if (/https?:\/\/|<\/?a\b|href=|&quot;|["\uFFFD]/iu.test(doi)) return ''
  return doi.split('/').some((part) => part === '.' || part === '..') ? '' : doi
}

export function doiUrl(doi: string) {
  // Encode the path segment by segment so #, ? and % remain part of the DOI.
  return 'https://doi.org/' + doi.split('/').map(encodeURIComponent).join('/')
}
