SELECT count(*) AS publication_count FROM fertilizer.publications;
SELECT count(*) AS category_count FROM fertilizer.categories;
SELECT count(*) AS crop_count FROM fertilizer.handbook_entries;
SELECT count(*) AS source_table_count FROM fertilizer.source_tables;
SELECT count(*) AS preferred_table_count FROM fertilizer.preferred_tables;
SELECT count(*) AS structured_recommendation_count FROM fertilizer.fertilizer_recommendations;
SELECT count(*) AS pending_recommendation_review_count
FROM fertilizer.fertilizer_recommendations WHERE verification_status='pending_source_review';
SELECT count(*) AS pdf_verified_count
FROM fertilizer.handbook_entries WHERE review_status = 'pdf_verified';
SELECT count(*) AS incomplete_crop_count
FROM fertilizer.handbook_entries
WHERE cultivation_notes = '' OR soil_adaptation = '' OR fertilization_notes = '';
SELECT count(*) AS cultivation_recommendation_count FROM fertilizer.cultivation_recommendations;
