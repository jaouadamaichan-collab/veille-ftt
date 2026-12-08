-- Migration du 8 décembre 2026 : nouveau type de source « gdelt » (presse mondiale, 65 langues).
-- À exécuter une fois dans SQL Editor AVANT l'import de la configuration (action « import-config-maj-sources »).
alter table sources drop constraint if exists sources_type_check;
alter table sources add constraint sources_type_check check (type in ('rss', 'serper', 'gdelt'));
