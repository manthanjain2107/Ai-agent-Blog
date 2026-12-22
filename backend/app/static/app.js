function escapeHtml(str) {
    if (!str) return '';
    return String(str).replace(/[&<>"']/g, m => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[m]));
}

// FinTrade AI Admin Dashboard Client Controller
document.addEventListener("DOMContentLoaded", () => {
    // 1. Auth Guard
    const token = localStorage.getItem("admin_token");
    if (!token && window.location.pathname !== "/login.html") {
        window.location.href = "/login.html";
        return;
    }

    // Logout handling
    const logoutBtn = document.getElementById("logout-btn");
    if (logoutBtn) {
        logoutBtn.addEventListener("click", () => {
            localStorage.removeItem("admin_token");
            window.location.href = "/login.html";
        });
    }

    // State Variables
    let selectedEventId = null;
    let activeArticleId = null;
    let researchData = null;

    // Elements
    const storiesContainer = document.getElementById("stories-container");
    const emptyState = document.getElementById("empty-state");
    const activeWorkspace = document.getElementById("active-workspace");

    // Filters & Tabs
    const filterPeriod = document.getElementById("filter-period");
    const filterCategory = document.getElementById("filter-category");
    const filterRegion = document.getElementById("filter-region");
    const filterSource = document.getElementById("filter-source");
    const tabRankedEvents = document.getElementById("tab-ranked-events");
    const tabRawFeed = document.getElementById("tab-raw-feed");
    const filtersToolbar = document.getElementById("filters-toolbar");

    let currentViewMode = "ranked"; // 'ranked' or 'raw'

    if (tabRankedEvents && tabRawFeed) {
        tabRankedEvents.addEventListener("click", () => {
            currentViewMode = "ranked";
            tabRankedEvents.style.background = "var(--accent-blue, #2563eb)";
            tabRankedEvents.style.color = "#fff";
            tabRawFeed.style.background = "var(--bg-card, #1e222d)";
            tabRawFeed.style.color = "var(--text-secondary, #94a3b8)";
            if (filtersToolbar) filtersToolbar.style.display = "flex";
            loadStories();
        });

        tabRawFeed.addEventListener("click", () => {
            currentViewMode = "raw";
            tabRawFeed.style.background = "var(--accent-blue, #2563eb)";
            tabRawFeed.style.color = "#fff";
            tabRankedEvents.style.background = "var(--bg-card, #1e222d)";
            tabRankedEvents.style.color = "var(--text-secondary, #94a3b8)";
            if (filtersToolbar) filtersToolbar.style.display = "none";
            loadRawFeed();
        });
    }

    // Fetch and render raw articles stream
    async function loadRawFeed() {
        try {
            storiesContainer.innerHTML = `<div style="color: var(--text-secondary); text-align:center; padding:25px; font-size:12px;">⏳ Loading today's incoming news dispatches...</div>`;
            const response = await fetch("/api/news/raw-today?limit=50", {
                headers: { "Authorization": `Bearer ${token}` }
            });
            if (response.status === 401) {
                localStorage.removeItem("admin_token");
                window.location.href = "/login.html";
                return;
            }
            if (!response.ok) {
                throw new Error(`Server returned ${response.status}`);
            }
            const articles = await response.json();
            renderRawFeed(articles);
        } catch (err) {
            console.error("Failed to load raw feed:", err);
            storiesContainer.innerHTML = `<div style="color: var(--accent-red); font-size:13px; padding:15px; text-align:center;">Failed to fetch raw feed: ${err.message || 'Server error'}.</div>`;
        }
    }

    function renderRawFeed(articles) {
        storiesContainer.innerHTML = "";
        if (!Array.isArray(articles) || articles.length === 0) {
            storiesContainer.innerHTML = `
                <div style="color: var(--text-secondary); text-align:center; padding:30px 15px; font-size:13px;">
                    <p style="margin-bottom: 8px;">No raw articles recorded for today yet.</p>
                    <p style="font-size: 11px; opacity: 0.8;">Click <strong>'Sync News Ingestion'</strong> above to pull live feeds.</p>
                </div>`;
            return;
        }

        articles.forEach(art => {
            const importanceClass = art.importance_score >= 85 ? 'critical' : (art.importance_score >= 70 ? 'high' : (art.importance_score >= 50 ? 'medium' : 'low'));
            const importanceLabel = art.criticality_tier || (art.importance_score >= 85 ? 'CRITICAL' : (art.importance_score >= 70 ? 'HIGH' : (art.importance_score >= 50 ? 'MEDIUM' : 'LOW')));
            
            // Format Live Published Time
            let pubTimeStr = "Recent";
            if (art.published_at) {
                const pd = new Date(art.published_at);
                pubTimeStr = pd.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }) + " • " + pd.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
            }

            // Format Ingestion Time
            let ingestedTimeStr = "";
            if (art.collected_at) {
                const cd = new Date(art.collected_at);
                ingestedTimeStr = cd.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }) + " • " + cd.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
            }

            const card = document.createElement("div");
            card.className = "story-card";
            card.style.cursor = "pointer";
            card.innerHTML = `
                <div class="story-header">
                    <span class="importance-pill ${importanceClass.toLowerCase()}">${importanceLabel} • ${art.importance_score}</span>
                    <span class="source-count" style="font-size: 11px;">${art.source_name}</span>
                </div>
                <h4 class="story-title" style="margin-top: 5px;">${art.title}</h4>
                <div class="story-meta" style="margin-top: 6px; display: flex; flex-direction: column; gap: 4px;">
                    <div style="display:flex; justify-content:space-between; align-items:center;">
                        <span style="font-size: 11px; font-weight: 600; color: var(--text-primary);">${(art.status || 'PROCESSED').toUpperCase()}</span>
                        <div>
                            ${art.event_id ? `<span style="color: var(--accent-blue, #38bdf8); font-weight:600; font-size:11px;">Event #${art.event_id}</span>` : `<span style="color: var(--text-secondary); font-size:11px;">Unclustered</span>`}
                            ${art.url ? `<a href="${art.url}" target="_blank" rel="noopener noreferrer" style="margin-left:8px; text-decoration:none; color:var(--text-secondary);" title="Open Original Article" onclick="event.stopPropagation();">🔗</a>` : ''}
                        </div>
                    </div>
                    <div style="font-size: 10.5px; color: var(--text-secondary); display: flex; flex-direction: column; gap: 2px; border-top: 1px solid rgba(255,255,255,0.06); padding-top: 4px;">
                        <div>📰 <strong>Published:</strong> <span style="color: var(--text-primary);">${pubTimeStr}</span></div>
                        ${ingestedTimeStr ? `<div>⚡ <strong>Ingested:</strong> <span>${ingestedTimeStr}</span></div>` : ''}
                    </div>
                </div>
            `;

            card.addEventListener("click", async () => {
                document.querySelectorAll(".story-card").forEach(c => c.classList.remove("active"));
                card.classList.add("active");
                if (art.event_id) {
                    selectEvent(art.event_id);
                } else {
                    // Display workspace immediately with loading placeholders
                    emptyState.style.display = "none";
                    activeWorkspace.style.display = "flex";
                    document.getElementById("active-event-title").textContent = art.title;
                    document.getElementById("active-event-meta").textContent = `Raw Dispatch • Source: ${art.source_name} • Linking to intelligence event...`;
                    document.getElementById("editor-title").value = art.title;
                    document.getElementById("editor-body").value = `${art.description || ''}\n\nOriginal Source URL: ${art.url || 'N/A'}`;

                    // Set loading states in research cards
                    document.getElementById("research-what-happened").innerHTML = '<li><span style="color:var(--text-secondary);">Connecting intelligence engine & gathering facts...</span></li>';
                    const srcListEl = document.getElementById("research-source-articles");
                    if (srcListEl) srcListEl.innerHTML = '<li><span style="color:var(--text-secondary);">Loading primary source dispatches...</span></li>';
                    document.getElementById("research-comparables").innerHTML = '<li><span style="color:var(--text-secondary);">Searching Google News RSS & web intelligence...</span></li>';
                    const rippleEl = document.getElementById("industry-ripple-container");
                    if (rippleEl) rippleEl.innerHTML = '<div style="font-size:12.5px; color:var(--text-secondary); text-align:center; padding: 25px 0;">Evaluating industry & competitor impact...</div>';
                    const rippleBadge = document.getElementById("ripple-sector-badge");
                    if (rippleBadge) rippleBadge.style.display = "none";
                    document.getElementById("research-disclosures").innerHTML = '<div style="grid-column: span 2; font-size:13px; color:var(--text-secondary)">Loading disclosures...</div>';
                    document.getElementById("research-macro").innerHTML = '<div style="font-size:13px; color:var(--text-secondary)">Loading macro indicators...</div>';

                    try {
                        const res = await fetch(`/api/news/articles/${art.id}/ensure-event`, {
                            method: "POST",
                            headers: { "Authorization": `Bearer ${token}` }
                        });
                        if (res.ok) {
                            const data = await res.json();
                            if (data.event_id) {
                                art.event_id = data.event_id;
                                // Update card badge in-place
                                const badgeContainer = card.querySelector(".story-meta div > div");
                                if (badgeContainer) {
                                    badgeContainer.innerHTML = `<span style="color: var(--accent-blue, #38bdf8); font-weight:600; font-size:11px;">Event #${data.event_id}</span>${art.url ? `<a href="${art.url}" target="_blank" rel="noopener noreferrer" style="margin-left:8px; text-decoration:none; color:var(--text-secondary);" title="Open Original Article" onclick="event.stopPropagation();">🔗</a>` : ''}`;
                                }
                                selectEvent(data.event_id);
                            }
                        } else {
                            document.getElementById("active-event-meta").textContent = `Raw Dispatch • Source: ${art.source_name} • Score: ${art.importance_score}`;
                        }
                    } catch (err) {
                        console.error("Failed to link event for article:", err);
                        document.getElementById("active-event-meta").textContent = `Raw Dispatch • Source: ${art.source_name} • Score: ${art.importance_score}`;
                    }
                }
            });
            storiesContainer.appendChild(card);
        });
    }

    // Fetch and render top stories
    async function loadStories() {
        try {
            const period = filterPeriod.value;
            const category = filterCategory.value;
            const region = filterRegion.value;
            const sourceId = filterSource ? filterSource.value : "";

            let url = `/api/news/top?period=${period}`;
            if (category) url += `&category=${category}`;
            if (region) url += `&region=${region}`;
            if (sourceId) url += `&source_id=${sourceId}`;

            const response = await fetch(url, {
                headers: { "Authorization": `Bearer ${token}` }
            });

            if (response.status === 401) {
                localStorage.removeItem("admin_token");
                window.location.href = "/login.html";
                return;
            }

            const stories = await response.json();
            renderStoriesList(stories);
        } catch (err) {
            console.error("Failed to load stories:", err);
            storiesContainer.innerHTML = `<div style="color: var(--accent-red); font-size:14px; padding:10px;">Failed to fetch stories from API.</div>`;
        }
    }

    // Render ranked events cards
    function renderStoriesList(stories) {
        storiesContainer.innerHTML = "";
        if (stories.length === 0) {
            storiesContainer.innerHTML = `<div style="color: var(--text-secondary); text-align:center; padding-top:20px; font-size:13px;">No events match filters.</div>`;
            return;
        }

        stories.forEach(ev => {
            const importanceClass = ev.importance_score >= 85 ? 'critical' : (ev.importance_score >= 70 ? 'high' : (ev.importance_score >= 50 ? 'medium' : 'low'));
            const importanceLabel = ev.importance_score >= 85 ? 'CRITICAL' : (ev.importance_score >= 70 ? 'HIGH' : (ev.importance_score >= 50 ? 'MEDIUM' : 'LOW'));

            // Live Platform Published Timestamp
            const pubTimestamp = ev.published_at || (ev.primary_article && ev.primary_article.published_at) || ev.event_time;
            let pubTimeStr = "Today";
            if (pubTimestamp) {
                const pd = new Date(pubTimestamp);
                pubTimeStr = pd.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }) 
                           + " • " 
                           + pd.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
            }

            // System Ingestion / Latest Cluster Refresh Timestamp
            const ingestedTimestamp = ev.collected_at || (ev.primary_article && ev.primary_article.collected_at) || ev.latest_update;
            let ingestedTimeStr = "";
            if (ingestedTimestamp) {
                const id_date = new Date(ingestedTimestamp);
                ingestedTimeStr = id_date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }) 
                                + " • " 
                                + id_date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
            }

            const tickerOrRegion = ev.company ? ev.company.ticker : (ev.region || 'MACRO');

            const card = document.createElement("div");
            card.className = `story-card ${selectedEventId === ev.event_id ? 'active' : ''}`;
            card.innerHTML = `
                <div class="story-header">
                    <span class="importance-pill ${importanceClass}">${importanceLabel} • ${ev.importance_score}</span>
                    <span class="source-count">${ev.source_count} sources</span>
                </div>
                <h4 class="story-title">${ev.title}</h4>
                <div class="story-meta" style="margin-top: 6px; display: flex; flex-direction: column; gap: 4px;">
                    <div style="display: flex; justify-content: space-between; align-items: center;">
                        <span>${ev.event_type} • <strong style="color: var(--accent-blue, #38bdf8);">${tickerOrRegion}</strong></span>
                    </div>
                    <div style="font-size: 10.5px; color: var(--text-secondary); display: flex; flex-direction: column; gap: 2px; border-top: 1px solid rgba(255,255,255,0.06); padding-top: 4px;">
                        <div>📰 <strong>Published:</strong> <span style="color: var(--text-primary);">${pubTimeStr}</span></div>
                        ${ingestedTimeStr ? `<div>⚡ <strong>Ingested:</strong> <span>${ingestedTimeStr}</span></div>` : ''}
                    </div>
                </div>
            `;

            card.addEventListener("click", () => {
                // Remove active classes
                document.querySelectorAll(".story-card").forEach(c => c.classList.remove("active"));
                card.classList.add("active");
                selectEvent(ev);
            });
            storiesContainer.appendChild(card);
        });
    }

    // AbortController for race-condition-free event switching
    let currentResearchAbortController = null;

    // Event selection handling
    async function selectEvent(ev) {
        const eventId = typeof ev === "object" ? (ev.event_id || ev.id) : ev;
        selectedEventId = eventId;
        emptyState.style.display = "none";
        activeWorkspace.style.display = "flex";

        // Cancel any pending research fetch from previous clicks
        if (currentResearchAbortController) {
            currentResearchAbortController.abort();
        }
        currentResearchAbortController = new AbortController();
        const signal = currentResearchAbortController.signal;

        // Instant UI Header & Meta update from clicked card
        if (typeof ev === "object") {
            document.getElementById("active-event-title").textContent = ev.title || "Loading event...";
            document.getElementById("active-event-meta").textContent = `${ev.event_type || 'General'} • Region: ${ev.region || 'IN'} • Loading latest research...`;
        }

        // Clear old editorial/article inputs to avoid bleeding previous article data
        activeArticleId = null;
        document.getElementById("editor-title").value = "";
        document.getElementById("editor-body").value = "";
        document.getElementById("editor-body").placeholder = "Loading draft or click 'Generate Blog Draft' in Research Context...";
        document.getElementById("editor-version-dropdown").innerHTML = '<option value="">No Draft Created Yet</option>';
        document.getElementById("fact-check-tbody").innerHTML = '<tr><td colspan="3" style="text-align:center; color:var(--text-secondary);">No blog draft generated yet. Go to Research tab to build draft.</td></tr>';
        document.getElementById("btn-publish").style.display = "none";
        document.getElementById("btn-approve").style.display = "none";
        document.getElementById("btn-reject").style.display = "none";
        updateStatusDisplay("uncreated");

        // Set fast loading placeholders in research cards
        document.getElementById("research-what-happened").innerHTML = '<li><span style="color:var(--text-secondary);">Loading verified facts...</span></li>';
        const sourceArticlesEl = document.getElementById("research-source-articles");
        if (sourceArticlesEl) sourceArticlesEl.innerHTML = '<li><span style="color:var(--text-secondary);">Loading primary source articles...</span></li>';
        document.getElementById("research-comparables").innerHTML = '<li><span style="color:var(--text-secondary);">Searching Google News RSS & web intelligence...</span></li>';
        const rippleEl = document.getElementById("industry-ripple-container");
        if (rippleEl) rippleEl.innerHTML = '<div style="font-size:12.5px; color:var(--text-secondary); text-align:center; padding: 25px 0;">Evaluating industry & competitor impact...</div>';
        const rippleBadge = document.getElementById("ripple-sector-badge");
        if (rippleBadge) rippleBadge.style.display = "none";
        document.getElementById("research-disclosures").innerHTML = '<div style="grid-column: span 2; font-size:13px; color:var(--text-secondary)">Loading disclosures...</div>';
        document.getElementById("research-macro").innerHTML = '<div style="font-size:13px; color:var(--text-secondary)">Loading macro indicators...</div>';

        try {
            const response = await fetch(`/api/news/events/${eventId}/research`, {
                headers: { "Authorization": `Bearer ${token}` },
                signal: signal
            });

            if (signal.aborted || selectedEventId !== eventId) {
                return;
            }

            researchData = await response.json();
            renderResearchPane(researchData);

            // If an existing draft was previously generated for this exact event, load it into the editor
            if (researchData.existing_draft) {
                activeArticleId = researchData.existing_draft.published_article_id;
                document.getElementById("editor-title").value = researchData.existing_draft.title || "";
                document.getElementById("editor-body").value = researchData.existing_draft.draft || "";
                updateStatusDisplay(researchData.existing_draft.quality_status || researchData.existing_draft.status);
                fetchVersionsList();
            } else {
                document.getElementById("editor-body").placeholder = "No blog draft generated yet for this story. Click 'Generate Blog Draft' in the Research Context tab to create one.";
            }
        } catch (err) {
            if (err.name === "AbortError") {
                return; // Normal cancellation on fast clicking
            }
            console.error("Failed to load research:", err);
        }
    }

    // Render Research Details
    function renderResearchPane(data) {
        document.getElementById("active-event-title").textContent = data.event.title;
        document.getElementById("active-event-meta").textContent = `${data.event.event_type} • Region: ${data.event.region} • Updated: ${new Date(data.event.latest_update_at).toLocaleTimeString()}`;

        // Data Gaps
        const gapsCard = document.getElementById("data-gaps-card");
        const gapsContainer = document.getElementById("data-gaps-container");
        if (data.data_gaps && data.data_gaps.length > 0) {
            gapsCard.style.display = "flex";
            gapsContainer.innerHTML = "<strong>Data Gaps Recorded:</strong><br>" + data.data_gaps.map(g => `• ${g}`).join("<br>");
        } else {
            gapsCard.style.display = "none";
        }

        // What Happened list
        const whatHappened = document.getElementById("research-what-happened");
        whatHappened.innerHTML = data.current_facts.length > 0
            ? data.current_facts.map(f => `<li><strong>${f.metric}</strong>: ${f.value} <span style="font-size:11px;color:var(--text-secondary)">(${f.source})</span></li>`).join("")
            : "<li>No event facts parsed yet.</li>";

        // Contributing Primary Source Articles
        const sourceArticlesList = document.getElementById("research-source-articles");
        if (sourceArticlesList) {
            if (data.sources && data.sources.length > 0) {
                sourceArticlesList.innerHTML = data.sources.map(s => {
                    const pubDateStr = s.published_at ? ` <span style="font-size:10.5px; color:var(--text-secondary);">(${new Date(s.published_at).toLocaleDateString('en-US', {month:'short', day:'numeric'})} • ${new Date(s.published_at).toLocaleTimeString([], {hour: '2-digit', minute:'2-digit'})})</span>` : '';
                    const link = s.url ? `<a href="${s.url}" target="_blank" rel="noopener noreferrer" style="color:var(--accent-blue, #38bdf8); text-decoration:underline;">${s.title || s.name}</a>` : `<strong>${s.title || s.name}</strong>`;
                    return `<li><strong>[${s.name || 'News Source'}]</strong> ${link}${pubDateStr}</li>`;
                }).join("");
            } else {
                sourceArticlesList.innerHTML = "<li>No contributing primary source articles linked.</li>";
            }
        }

        // Comparable Events
        const comparables = document.getElementById("research-comparables");
        comparables.innerHTML = data.comparable_events && data.comparable_events.length > 0
            ? data.comparable_events.map(e => {
                const link = e.url ? `<a href="${e.url}" target="_blank" rel="noopener noreferrer" style="color:var(--accent-color); text-decoration:underline;">${e.title}</a>` : `<strong>${e.title}</strong>`;
                const dateStr = e.event_date ? ` (${e.event_date})` : '';
                const scoreStr = e.similarity_score ? ` - Sim score: ${Number(e.similarity_score).toFixed(2)}` : '';
                return `<li>${link}${dateStr}${scoreStr}</li>`;
            }).join("")
            : "<li>No comparable historical events retrieved from web search.</li>";

        // Official Disclosures
        const disclosures = document.getElementById("research-disclosures");
        disclosures.innerHTML = "";
        if (data.official_disclosures && data.official_disclosures.length > 0) {
            // Group by period/year
            data.official_disclosures.forEach(disc => {
                const box = document.createElement("div");
                box.className = "metric-box";
                box.innerHTML = `
                    <div class="metric-value">${disc.value}</div>
                    <div class="metric-label">${disc.metric} (${disc.period || 'Annual'})</div>
                    <div style="font-size: 9px; color: var(--text-secondary); margin-top:2px;">Source: ${disc.source}</div>
                `;
                disclosures.appendChild(box);
            });
        } else {
            disclosures.innerHTML = `<div style="grid-column: span 2; font-size:13px; color:var(--text-secondary)">No official company disclosures available.</div>`;
        }

        // Macro indicators
        const macro = document.getElementById("research-macro");
        macro.innerHTML = "";
        if (data.macro_context && data.macro_context.facts && data.macro_context.facts.length > 0) {
            data.macro_context.facts.forEach(f => {
                const row = document.createElement("div");
                row.className = "macro-box";
                row.innerHTML = `
                    <span><strong>${f.metric}</strong></span>
                    <span>${f.value} <span style="font-size:10px; color:var(--text-secondary);">(${f.source})</span></span>
                `;
                macro.appendChild(row);
            });
        } else {
            macro.innerHTML = `<div style="font-size:13px; color:var(--text-secondary)">No relevant macro-indicators seeded for this category.</div>`;
        }

        // Previous Coverage
        const previous = document.getElementById("research-previous");
        previous.innerHTML = (data.previous_publications && data.previous_publications.length > 0)
            ? data.previous_publications.map(p => `<li><strong>${p.title}</strong> <span style="font-size:11px; color:var(--accent-blue);">(${p.status})</span></li>`).join("")
            : "<li style='color:var(--text-secondary);'>✨ <em>No prior FinTrade articles found for this topic. Editorial angle is 100% fresh!</em></li>";

        // Contributing source articles list
        const sourceArticles = document.getElementById("research-source-articles");
        if (sourceArticles) {
            sourceArticles.innerHTML = "";
            if (data.sources && data.sources.length > 0) {
                data.sources.forEach(src => {
                    const li = document.createElement("li");
                    const dateStr = src.published_at ? new Date(src.published_at).toLocaleDateString("en-IN", {
                        day: 'numeric',
                        month: 'short',
                        year: 'numeric',
                        hour: '2-digit',
                        minute: '2-digit'
                    }) : "Date Unknown";

                    li.innerHTML = `
                        <div style="display:flex; justify-content:space-between; align-items:flex-start; margin-bottom:4px;">
                            <strong style="color:var(--text-primary); font-size:13.5px;">${src.title || 'Official Disclosure / Release'}</strong>
                            <span style="font-size:11px; background:rgba(30,144,255,0.1); color:#1e90ff; padding:2px 8px; border-radius:10px; font-weight:bold; white-space:nowrap; margin-left:8px;">
                                ${src.name}
                            </span>
                        </div>
                        <div style="display:flex; justify-content:space-between; align-items:center; font-size:11px; color:var(--text-secondary);">
                            <span>Published: ${dateStr}</span>
                            <a href="${src.url}" target="_blank" style="color:#1e90ff; text-decoration:none; display:inline-flex; align-items:center; gap:2px; font-weight:500;">
                                View Official Source ↗
                            </a>
                        </div>
                    `;
                    sourceArticles.appendChild(li);
                });
            } else {
                sourceArticles.innerHTML = "<li>No contributing source articles listed.</li>";
            }
        }

        // Render Industry & Competitor Ripple Effects
        renderIndustryRipple(data.industry_ripple_effects);
    }

    // Dynamic Competitor & Industry Ripple Effects Renderer (Strict Anti-Hallucination)
    function renderIndustryRipple(ripple) {
        const container = document.getElementById("industry-ripple-container");
        const sectorBadge = document.getElementById("ripple-sector-badge");
        if (!container) return;
        container.innerHTML = "";

        const hasBeneficiaries = ripple && Array.isArray(ripple.beneficiaries) && ripple.beneficiaries.length > 0;
        const hasPressure = ripple && Array.isArray(ripple.under_pressure) && ripple.under_pressure.length > 0;
        const hasRealignment = ripple && ripple.sector_realignment;

        // Strict Empty State: If no verified competitor or sector impact exists, render an honest empty box
        if (!hasBeneficiaries && !hasPressure && !hasRealignment) {
            if (sectorBadge) sectorBadge.style.display = "none";
            container.innerHTML = `
                <div style="padding: 28px 14px; font-size: 12.5px; color: var(--text-secondary); text-align: center; border: 1px dashed rgba(255, 255, 255, 0.08); border-radius: 8px; margin-top: 6px; line-height: 1.5;">
                    No direct competitor or industry ripple effects identified for this event.
                </div>
            `;
            return;
        }

        // Show Sector Badge if present
        if (sectorBadge) {
            if (ripple.sector) {
                sectorBadge.textContent = ripple.sector;
                sectorBadge.style.display = "inline-block";
            } else {
                sectorBadge.style.display = "none";
            }
        }

        let html = `<div style="display: flex; flex-direction: column; gap: 10px; margin-top: 4px;">`;

        // 1. Direct Beneficiaries (Gainers)
        if (hasBeneficiaries) {
            html += `
                <div>
                    <div style="font-size: 10.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.6px; color: #00e676; margin-bottom: 5px; display: flex; align-items: center; gap: 5px;">
                        <span>▲</span> Direct Beneficiaries
                    </div>
                    <div style="display: flex; flex-direction: column; gap: 6px;">
            `;
            ripple.beneficiaries.forEach(b => {
                html += `
                    <div style="background: rgba(0, 230, 118, 0.05); border: 1px solid rgba(0, 230, 118, 0.18); border-radius: 6px; padding: 7px 10px;">
                        <div style="font-size: 12px; font-weight: 600; color: #e8f5e9; margin-bottom: 2px;">${escapeHtml(b.entity)}</div>
                        <div style="font-size: 11.5px; color: var(--text-secondary); line-height: 1.35;">${escapeHtml(b.thesis)}</div>
                    </div>
                `;
            });
            html += `</div></div>`;
        }

        // 2. Under Pressure (At Risk Rivals)
        if (hasPressure) {
            html += `
                <div>
                    <div style="font-size: 10.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.6px; color: #ff5252; margin-bottom: 5px; display: flex; align-items: center; gap: 5px;">
                        <span>▼</span> Under Pressure
                    </div>
                    <div style="display: flex; flex-direction: column; gap: 6px;">
            `;
            ripple.under_pressure.forEach(u => {
                html += `
                    <div style="background: rgba(255, 82, 82, 0.05); border: 1px solid rgba(255, 82, 82, 0.18); border-radius: 6px; padding: 7px 10px;">
                        <div style="font-size: 12px; font-weight: 600; color: #ffebee; margin-bottom: 2px;">${escapeHtml(u.entity)}</div>
                        <div style="font-size: 11.5px; color: var(--text-secondary); line-height: 1.35;">${escapeHtml(u.thesis)}</div>
                    </div>
                `;
            });
            html += `</div></div>`;
        }

        // 3. Sector Realignment
        if (hasRealignment) {
            html += `
                <div style="background: rgba(0, 229, 255, 0.05); border-left: 3px solid var(--accent-cyan); padding: 8px 10px; border-radius: 0 6px 6px 0; font-size: 11.5px; line-height: 1.4; color: var(--text-primary);">
                    <strong style="color: var(--accent-cyan);">Sector Realignment:</strong> ${escapeHtml(ripple.sector_realignment)}
                </div>
            `;
        }

        html += `</div>`;
        container.innerHTML = html;
    }

    // Tabs navigation
    document.querySelectorAll(".tab-btn").forEach(btn => {
        btn.addEventListener("click", () => {
            const targetPane = btn.getAttribute("data-tab");
            switchTab(targetPane);
        });
    });

    function switchTab(paneId) {
        document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
        document.querySelectorAll(".tab-pane").forEach(p => p.classList.remove("active"));

        const selectedBtn = document.querySelector(`.tab-btn[data-tab="${paneId}"]`);
        if (selectedBtn) selectedBtn.classList.add("active");

        const selectedPane = document.getElementById(paneId);
        if (selectedPane) selectedPane.classList.add("active");
    }

    // LangGraph Loading Spinner Steps Orchestrator
    const loadingOverlay = document.getElementById("loading-overlay");
    const triggerBtn = document.getElementById("btn-trigger-generation");
    const regenBtn = document.getElementById("btn-regenerate-draft");

    async function triggerDraftGeneration() {
        if (!selectedEventId) return;
        const targetEventId = selectedEventId;

        // Disable buttons & show loading
        triggerBtn.disabled = true;
        regenBtn.disabled = true;
        loadingOverlay.style.display = "flex";

        // Reset loader steps
        const steps = ["step-ingest", "step-analyze", "step-outline", "step-draft", "step-verify"];
        steps.forEach(sid => {
            const el = document.getElementById(sid);
            if (el) el.className = "loading-step";
        });

        // Sequence mock animations to show node changes
        let stepIdx = 0;
        const stepInterval = setInterval(() => {
            if (stepIdx < steps.length) {
                const el = document.getElementById(steps[stepIdx]);
                if (el) el.className = "loading-step active";
                if (stepIdx > 0) {
                    const prevEl = document.getElementById(steps[stepIdx - 1]);
                    if (prevEl) prevEl.className = "loading-step completed";
                }
                stepIdx++;
            } else {
                clearInterval(stepInterval);
            }
        }, 1500);

        try {
            const response = await fetch(`/api/news/events/${targetEventId}/blog`, {
                method: "POST",
                headers: { "Authorization": `Bearer ${token}` }
            });

            clearInterval(stepInterval);
            loadingOverlay.style.display = "none";
            triggerBtn.disabled = false;
            regenBtn.disabled = false;

            if (response.ok) {
                const data = await response.json();
                if (selectedEventId === targetEventId) {
                    loadArticleWorkspace(data);
                }
            } else {
                alert("Failed to generate blog draft for this event.");
            }
        } catch (err) {
            clearInterval(stepInterval);
            loadingOverlay.style.display = "none";
            triggerBtn.disabled = false;
            regenBtn.disabled = false;
            console.error("Draft generation failed:", err);
            alert("Draft generation crashed.");
        }
    }

    triggerBtn.addEventListener("click", triggerDraftGeneration);
    regenBtn.addEventListener("click", triggerDraftGeneration);

    // Populates editor & checklists from LangGraph results
    function loadArticleWorkspace(data) {
        activeArticleId = data.published_article_id;

        // Set editorial editor inputs
        document.getElementById("editor-title").value = data.title || "";
        document.getElementById("editor-body").value = data.draft || "";

        // Set status
        updateStatusDisplay(data.quality_status || "passed");

        // Populate versions dropdown
        fetchVersionsList();

        // Populate claims check list
        if (data.fact_checklist) {
            renderFactChecklist(data.fact_checklist);
        }

        // Switch view to editor
        switchTab("tab-editor");
    }

    function updateStatusDisplay(status) {
        const textEl = document.getElementById("article-status-text");
        const dotEl = document.getElementById("status-draft-dot");

        let label = "Draft";
        let color = "var(--text-secondary)";

        if (status === "uncreated") {
            label = "No Draft Created Yet";
            color = "var(--text-secondary)";
            document.getElementById("btn-publish").style.display = "none";
            document.getElementById("btn-approve").style.display = "none";
            document.getElementById("btn-reject").style.display = "none";
        } else if (status === "passed") {
            label = "FACT CHECKED (Draft)";
            color = "var(--accent-green)";
            document.getElementById("btn-publish").style.display = "none";
            document.getElementById("btn-approve").style.display = "inline-block";
            document.getElementById("btn-reject").style.display = "inline-block";
        } else if (status === "failed") {
            label = "COMPLIANCE GATES FAILED";
            color = "var(--accent-red)";
            document.getElementById("btn-approve").style.display = "none";
            document.getElementById("btn-reject").style.display = "inline-block";
        } else if (status === "needs_review") {
            label = "UNVERIFIED CLAIMS (Review Required)";
            color = "var(--accent-gold)";
            document.getElementById("btn-approve").style.display = "inline-block";
            document.getElementById("btn-reject").style.display = "inline-block";
        } else if (status === "approved") {
            label = "APPROVED";
            color = "var(--accent-cyan)";
            document.getElementById("btn-approve").style.display = "none";
            document.getElementById("btn-reject").style.display = "none";
            document.getElementById("btn-publish").style.display = "inline-block";
        } else if (status === "published") {
            label = "PUBLISHED";
            color = "var(--accent-green)";
            document.getElementById("btn-approve").style.display = "none";
            document.getElementById("btn-reject").style.display = "none";
            document.getElementById("btn-publish").style.display = "none";
        }

        textEl.textContent = label;
        dotEl.style.backgroundColor = color;
        dotEl.style.boxShadow = `0 0 6px ${color}`;
    }

    // Fetch and populate article versions dropdown
    async function fetchVersionsList() {
        if (!activeArticleId) return;
        try {
            const dropdown = document.getElementById("editor-version-dropdown");
            const response = await fetch(`/api/admin/articles/${activeArticleId}/versions`, {
                headers: { "Authorization": `Bearer ${token}` }
            });
            const versions = await response.json();

            dropdown.innerHTML = "";
            versions.forEach((v, idx) => {
                const opt = document.createElement("option");
                opt.value = v.id;
                opt.textContent = `Version ${v.version} (${new Date(v.created_at).toLocaleTimeString()}) — ${v.status_snapshot}`;
                dropdown.appendChild(opt);
            });

            // Add onchange handler once
            dropdown.onchange = async () => {
                const selectedVerId = dropdown.value;
                if (!selectedVerId) return;
                restoreVersion(selectedVerId);
            };
        } catch (err) {
            console.error("Failed to load versions:", err);
        }
    }

    // Restore older draft content
    async function restoreVersion(versionId) {
        try {
            const response = await fetch(`/api/admin/articles/${activeArticleId}/versions/${versionId}/restore`, {
                method: "POST",
                headers: { "Authorization": `Bearer ${token}` }
            });
            if (response.ok) {
                const artRes = await fetch(`/api/admin/articles/${activeArticleId}`, {
                    headers: { "Authorization": `Bearer ${token}` }
                });
                const art = await artRes.json();
                document.getElementById("editor-body").value = art.content;
                alert("Historical version restored to editor.");
                fetchVersionsList();
            }
        } catch (err) {
            console.error("Failed to restore version:", err);
        }
    }

    // Save changes
    document.getElementById("btn-save-draft").addEventListener("click", async () => {
        if (!activeArticleId) return;
        const title = document.getElementById("editor-title").value;
        const content = document.getElementById("editor-body").value;

        try {
            const response = await fetch(`/api/admin/articles/${activeArticleId}`, {
                method: "PUT",
                headers: {
                    "Content-Type": "application/json",
                    "Authorization": `Bearer ${token}`
                },
                body: JSON.stringify({ title, content })
            });

            if (response.ok) {
                alert("Changes saved. Created new version snapshot.");
                fetchVersionsList();
            } else {
                alert("Failed to save changes.");
            }
        } catch (err) {
            console.error("Save failed:", err);
        }
    });

    // Approve & Reject API calls
    document.getElementById("btn-approve").addEventListener("click", async () => {
        if (!activeArticleId) return;
        try {
            const response = await fetch(`/api/admin/articles/${activeArticleId}/approve`, {
                method: "POST",
                headers: { "Authorization": `Bearer ${token}` }
            });
            if (response.status === 401) {
                alert("Your admin session has expired or is invalid. Please log in to approve articles.");
                localStorage.removeItem("admin_token");
                window.location.href = "/login.html";
                return;
            }
            if (response.ok) {
                updateStatusDisplay("approved");
                if (confirm("Article approved successfully!\nIt is now live on the Public Homepage (public_home.html) as a Featured Story.\n\nWould you like to open the Public Homepage now?")) {
                    window.open("/public_home.html", "_blank");
                }
            } else {
                const errData = await response.json();
                alert(`Approval failed: ${errData.detail || "Server error"}`);
            }
        } catch (err) {
            console.error("Approval failed:", err);
        }
    });

    document.getElementById("btn-reject").addEventListener("click", async () => {
        if (!activeArticleId) return;
        try {
            const response = await fetch(`/api/admin/articles/${activeArticleId}/reject`, {
                method: "POST",
                headers: { "Authorization": `Bearer ${token}` }
            });
            if (response.status === 401) {
                alert("Your admin session has expired or is invalid. Please log in to perform this action.");
                localStorage.removeItem("admin_token");
                window.location.href = "/login.html";
                return;
            }
            if (response.ok) {
                updateStatusDisplay("rejected");
                alert("Article status set to rejected.");
            } else {
                const errData = await response.json();
                alert(`Rejection failed: ${errData.detail || "Server error"}`);
            }
        } catch (err) {
            console.error("Rejection failed:", err);
        }
    });

    // Publish to public website
    document.getElementById("btn-publish").addEventListener("click", async () => {
        if (!activeArticleId) return;
        try {
            const response = await fetch(`/api/admin/articles/${activeArticleId}/publish`, {
                method: "POST",
                headers: { "Authorization": `Bearer ${token}` }
            });
            if (response.status === 401) {
                alert("Your admin session has expired. Please log in to publish stories.");
                localStorage.removeItem("admin_token");
                window.location.href = "/login.html";
                return;
            }
            if (response.ok) {
                const result = await response.json();
                updateStatusDisplay("published");
                if (confirm(`Story published successfully!\n\nWould you like to view the live Public Blog Page now?`)) {
                    window.open(result.url, "_blank");
                }
            }
        } catch (err) {
            console.error("Publishing failed:", err);
        }
    });


    // Render claims list table
    function renderFactChecklist(checklist) {
        const tbody = document.getElementById("fact-check-tbody");
        tbody.innerHTML = "";

        if (!checklist || checklist.length === 0) {
            tbody.innerHTML = '<tr><td colspan="3" style="text-align:center; color:var(--text-secondary)">No factual claims checked in this draft.</td></tr>';
            return;
        }

        checklist.forEach(item => {
            const row = document.createElement("tr");

            const badgeClass = item.supported ? 'verified' : 'unverified';
            const badgeText = item.supported ? '✓ Supported' : '⚠ Unsupported';

            let sourceHtml = "None";
            if (item.sources && item.sources.length > 0) {
                sourceHtml = item.sources.map(src => {
                    const cleanUrl = src.url && src.url.startsWith("http") ? src.url : "#";
                    return `
                        <div class="tooltip-container">
                            <span style="border-bottom: 1px dashed var(--accent-cyan);">${src.name}</span>
                            <div class="tooltip-text">
                                <strong>Provenance Source:</strong> ${src.name}<br>
                                <strong>Reference URL:</strong> <a href="${cleanUrl}" target="_blank" style="color:var(--accent-cyan)">${cleanUrl}</a><br>
                                <strong>Retrieved Timestamp:</strong> ${src.retrieved_at ? new Date(src.retrieved_at).toLocaleString() : 'N/A'}
                            </div>
                        </div>
                    `;
                }).join(", ");
            } else {
                sourceHtml = `<span style="color: var(--accent-red)">Factual gap check failed.</span>`;
            }

            row.innerHTML = `
                <td><strong>${item.claim}</strong></td>
                <td><span class="status-badge-inline ${badgeClass}">${badgeText}</span></td>
                <td>${sourceHtml}</td>
            `;
            tbody.appendChild(row);
        });
    }

    // Ingestion Sync Button with Dynamic Pipeline Status Polling
    const runPipelineBtn = document.getElementById("run-pipeline-btn");
    if (runPipelineBtn) {
        runPipelineBtn.addEventListener("click", async () => {
            runPipelineBtn.disabled = true;
            runPipelineBtn.textContent = "⏳ Starting Sync...";

            try {
                const response = await fetch("/api/admin/pipeline/run", {
                    method: "POST",
                    headers: { "Authorization": `Bearer ${token}` }
                });

                if (response.ok) {
                    // Poll pipeline status dynamically
                    let pollInterval = setInterval(async () => {
                        try {
                            const statusRes = await fetch("/api/admin/pipeline/status", {
                                headers: { "Authorization": `Bearer ${token}` }
                            });
                            if (statusRes.ok) {
                                const statusData = await statusRes.json();
                                if (statusData.is_running) {
                                    runPipelineBtn.textContent = `⏳ ${statusData.stage_message || 'Processing...'}`;
                                } else {
                                    clearInterval(pollInterval);
                                    runPipelineBtn.disabled = false;
                                    runPipelineBtn.textContent = "Sync News Ingestion";
                                    // Refresh both ranked events and raw feed
                                    loadStories();
                                    loadRawFeed();
                                }
                            }
                        } catch (pollErr) {
                            console.warn("Pipeline status poll error:", pollErr);
                        }
                    }, 2000);

                    // Safety fallback: maximum 60 seconds polling
                    setTimeout(() => {
                        clearInterval(pollInterval);
                        runPipelineBtn.disabled = false;
                        runPipelineBtn.textContent = "Sync News Ingestion";
                        loadStories();
                        loadRawFeed();
                    }, 60000);
                } else {
                    const err = await response.json().catch(() => ({}));
                    if (response.status === 401) {
                        alert("Your admin session has expired. Please log in again to sync news.");
                        localStorage.removeItem("admin_token");
                        window.location.href = "/login.html";
                        return;
                    }
                    alert(`Sync failed: ${err.detail || 'Internal error'}`);
                    runPipelineBtn.disabled = false;
                    runPipelineBtn.textContent = "Sync News Ingestion";
                }
            } catch (err) {
                console.error("Sync failed:", err);
                alert("Network error: sync failed.");
                runPipelineBtn.disabled = false;
                runPipelineBtn.textContent = "Sync News Ingestion";
            }
        });
    }

    // Load and populate sources dropdown list
    async function loadSourcesFilter() {
        if (!filterSource) return;
        try {
            const response = await fetch("/api/news/sources", {
                headers: { "Authorization": `Bearer ${token}` }
            });
            if (response.ok) {
                const sources = await response.json();
                filterSource.innerHTML = '<option value="">All Sources</option>';
                sources.forEach(src => {
                    const opt = document.createElement("option");
                    opt.value = src.id;
                    opt.textContent = `${src.name} (${src.source_type.toUpperCase()})`;
                    filterSource.appendChild(opt);
                });
            }
        } catch (err) {
            console.error("Failed to load sources for filter:", err);
        }
    }

    // Trigger filters updates
    filterPeriod.addEventListener("change", loadStories);
    filterCategory.addEventListener("change", loadStories);
    filterRegion.addEventListener("change", loadStories);
    if (filterSource) {
        filterSource.addEventListener("change", loadStories);
    }

    // Initial Load
    loadSourcesFilter();
    loadStories();
});
