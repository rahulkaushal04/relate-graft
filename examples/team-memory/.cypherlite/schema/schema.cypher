CREATE RANGE INDEX `fact_slot` FOR (n:`Fact`) ON (n.`slot`);
CREATE CONSTRAINT `entity_key` FOR (n:`Entity`) REQUIRE (n.`key`) IS UNIQUE;
CREATE CONSTRAINT `episode_id` FOR (n:`Episode`) REQUIRE (n.`id`) IS UNIQUE;
CREATE CONSTRAINT `fact_id` FOR (n:`Fact`) REQUIRE (n.`id`) IS UNIQUE;
