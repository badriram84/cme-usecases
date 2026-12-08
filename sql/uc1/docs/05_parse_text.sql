-- ai_parse_document over the invoice PDFs in a Volume folder: one row per file with the parsed document as JSON text. Placeholders ${folder}, ${glob}.
SELECT regexp_extract(path, '[^/]+$', 0) AS file, CAST(ai_parse_document(content) AS STRING) AS parsed
FROM read_files('${folder}', format => 'binaryFile', pathGlobFilter => '${glob}')
