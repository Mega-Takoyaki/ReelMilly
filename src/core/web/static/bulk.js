(function () {
  const toolbar = document.getElementById("bulk-toolbar");
  const countEl = document.getElementById("bulk-count");
  const allCheckboxes = () => Array.from(document.querySelectorAll(".asset-checkbox"));

  if (!toolbar) return;

  const selected = new Set();

  function refreshToolbar() {
    if (selected.size === 0) {
      toolbar.hidden = true;
      return;
    }
    toolbar.hidden = false;
    countEl.textContent = `${selected.size}件を選択中`;
  }

  // 一覧のサムネイル・「表示中をすべて選択」。絞り込みで差し替わっても、下へスクロールして続きが増えても効くよう、documentで受ける
  document.addEventListener("change", (e) => {
    const checkbox = e.target.closest ? e.target.closest(".asset-checkbox") : null;
    if (!checkbox) return;
    if (checkbox.checked) selected.add(checkbox.value);
    else selected.delete(checkbox.value);
    refreshToolbar();
  });

  document.addEventListener("click", (e) => {
    const selectAllToggle = e.target.closest("#select-all-toggle");
    if (!selectAllToggle) return;
    const boxes = allCheckboxes();
    const shouldSelectAll = selected.size < boxes.length;
    boxes.forEach((checkbox) => {
      checkbox.checked = shouldSelectAll;
      if (shouldSelectAll) selected.add(checkbox.value);
      else selected.delete(checkbox.value);
    });
    selectAllToggle.textContent = shouldSelectAll ? "表示中の選択を解除" : "表示中をすべて選択";
    refreshToolbar();
  });

  // スマホでは、一括操作のバーを「件数 + 操作▾」だけに畳んでおき、必要なときに開く
  const bulkToggle = document.getElementById("bulk-toggle");
  if (bulkToggle) {
    bulkToggle.addEventListener("click", () => {
      const open = toolbar.classList.toggle("open");
      bulkToggle.textContent = open ? "操作 ▴" : "操作 ▾";
      bulkToggle.setAttribute("aria-expanded", String(open));
    });
  }

  window.addEventListener("grid-updated", () => {
    selected.clear(); // 表示する作品が変わるので、選択はリセットする
    refreshToolbar();
  });

  async function postJson(url, body) {
    const response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.error || `request failed: ${response.status}`);
    }
    return data;
  }

  [["bulk-noplan", false, "投稿予定なしにしました"], ["bulk-plan", true, "投稿予定に戻しました"]].forEach(([id, planned, message]) => {
    document.getElementById(id).addEventListener("click", async () => {
      if (selected.size === 0) return;
      try {
        const data = await postJson("/api/assets/post-plan", { asset_ids: Array.from(selected), planned });
        window.showToast(`${data.updated}件を${message}`, "success");
        setTimeout(() => window.location.reload(), 600);
      } catch (err) {
        window.showToast(`変更に失敗しました: ${err.message}`, "error");
      }
    });
  });

  // 今すぐ投稿: 選んだ作品を、1つの投稿にまとめて投稿する(ダイアログで、作品ごとのバージョンなどを選ぶ)
  const overlayButton = document.getElementById("bulk-overlay");
  if (overlayButton) {
    overlayButton.addEventListener("click", () => {
      if (selected.size === 0) return;
      if (window.openOverlayBatch) window.openOverlayBatch(Array.from(selected));
    });
  }
  const automaskButton = document.getElementById("bulk-automask");
  if (automaskButton) {
    automaskButton.addEventListener("click", () => {
      if (selected.size === 0) return;
      if (window.openAutomask) window.openAutomask(Array.from(selected));
    });
  }
  const postNowButton = document.getElementById("bulk-post-now");
  if (postNowButton) {
    postNowButton.addEventListener("click", () => {
      if (selected.size === 0) return;
      if (window.openPostNow) window.openPostNow(Array.from(selected));
    });
  }

  // 非表示: 既定の一覧に出さないだけ(フィルタで表示できる)
  [["bulk-hide", true], ["bulk-unhide", false]].forEach(([id, hidden]) => {
    document.getElementById(id).addEventListener("click", async () => {
      if (selected.size === 0) return;
      try {
        const data = await postJson("/api/assets/hidden", { asset_ids: Array.from(selected), hidden });
        window.showToast(hidden ? `${data.changed}件を非表示にしました（フィルタの「非表示」で見られます）` : `${data.changed}件を表示に戻しました`, "success");
        setTimeout(() => window.location.reload(), 600);
      } catch (err) {
        window.showToast(`変更に失敗しました: ${err.message}`, "error");
      }
    });
  });

  // イラストの印。付けた作品は既定の一覧から消え、自動投稿の対象から外れる(フィルタの「画風」で表示できる)
  [["bulk-illustration", true], ["bulk-unillustration", false]].forEach(([id, illustration]) => {
    document.getElementById(id).addEventListener("click", async () => {
      if (selected.size === 0) return;
      try {
        const data = await postJson("/api/assets/illustration", { asset_ids: Array.from(selected), illustration });
        window.showToast(
          illustration
            ? `${data.changed}件をイラストにしました（フィルタの「画風」で見られます）`
            : `${data.changed}件をフォトに戻しました`,
          "success"
        );
        setTimeout(() => window.location.reload(), 600);
      } catch (err) {
        window.showToast(`変更に失敗しました: ${err.message}`, "error");
      }
    });
  });

  // 破綻画像(キメラ)のマーク。付けた作品は既定の一覧から消える(フィルタで表示できる)
  [["bulk-broken", true], ["bulk-unbroken", false]].forEach(([id, broken]) => {
    document.getElementById(id).addEventListener("click", async () => {
      if (selected.size === 0) return;
      if (broken) {
        const ok = await window.confirmDialog(
          `選択した${selected.size}件を破綻画像（キメラ）にします。既定の一覧に表示されなくなり、SNS投稿の対象からも外れます（フィルタの「破綻画像」で表示できます）。よろしいですか？`
        );
        if (!ok) return;
      }
      try {
        const data = await postJson("/api/assets/broken", { asset_ids: Array.from(selected), broken });
        window.showToast(
          broken ? `${data.changed}件を破綻画像にしました` : `${data.changed}件の破綻画像のマークを解除しました`,
          "success"
        );
        setTimeout(() => window.location.reload(), 600);
      } catch (err) {
        window.showToast(`変更に失敗しました: ${err.message}`, "error");
      }
    });
  });

  // 透かし: 設定ダイアログを開く(プレビューには、選択した画像のうち最初の1枚を使う)
  document.getElementById("bulk-wm").addEventListener("click", () => {
    if (selected.size === 0) return;
    const ids = Array.from(selected);
    const firstImage = ids.find((id) => {
      const card = document.querySelector(`.asset-card[data-asset-id="${id}"] .asset-media`);
      return card && card.dataset.kind === "image";
    });
    if (!firstImage) {
      window.showToast("透かしを入れられるのは画像だけです（動画は未対応です）", "error");
      return;
    }
    window.openWatermarkDialog(ids, firstImage);
  });

  document.getElementById("bulk-wm-clear").addEventListener("click", async () => {
    if (selected.size === 0) return;
    const ok = await window.confirmDialog(`選択した${selected.size}件の透かしを外します（元のファイルに戻ります）。よろしいですか？`);
    if (!ok) return;
    try {
      const data = await postJson("/api/watermark/clear", { asset_ids: Array.from(selected) });
      window.showToast(`${data.cleared}件の透かしを外しました`, "success");
      setTimeout(() => window.location.reload(), 600);
    } catch (err) {
      window.showToast(`透かしを外せませんでした: ${err.message}`, "error");
    }
  });

  document.getElementById("bulk-trash").addEventListener("click", async () => {
    if (selected.size === 0) return;
    const ok = await window.confirmDialog(
      `選択した${selected.size}件をごみ箱へ移動します。よろしいですか？（ごみ箱から元に戻せます）`
    );
    if (!ok) return;
    try {
      const data = await postJson("/api/assets/trash", { asset_ids: Array.from(selected) });
      window.showToast(`${data.moved}件をごみ箱へ移動しました`, "success");
      setTimeout(() => window.location.reload(), 600);
    } catch (err) {
      window.showToast(`ごみ箱へ移動できませんでした: ${err.message}`, "error");
    }
  });

  document.getElementById("bulk-clear").addEventListener("click", () => {
    selected.clear();
    allCheckboxes().forEach((cb) => (cb.checked = false));
    const toggle = document.getElementById("select-all-toggle");
    if (toggle) toggle.textContent = "表示中をすべて選択";
    refreshToolbar();
  });

  document.getElementById("bulk-tag-apply").addEventListener("click", async () => {
    const tagName = document.getElementById("bulk-tag-input").value.trim();
    if (!tagName || selected.size === 0) return;
    try {
      const data = await postJson("/assets/bulk/tag", {
        asset_ids: Array.from(selected),
        tag_name: tagName,
      });
      window.showToast(`${data.updated}件にタグ「${tagName}」を付与しました`, "success");
      setTimeout(() => window.location.reload(), 600);
    } catch (err) {
      window.showToast(`タグ付与に失敗しました: ${err.message}`, "error");
    }
  });

  document.getElementById("bulk-folder-apply").addEventListener("click", async () => {
    const folderId = document.getElementById("bulk-folder-select").value;
    if (!folderId || selected.size === 0) return;
    try {
      const data = await postJson("/assets/bulk/folder", {
        asset_ids: Array.from(selected),
        folder_id: Number(folderId),
      });
      window.showToast(`${data.updated}件をフォルダに追加しました`, "success");
      setTimeout(() => window.location.reload(), 600);
    } catch (err) {
      window.showToast(`フォルダ追加に失敗しました: ${err.message}`, "error");
    }
  });

  [["bulk-ai-nsfw", "nsfw"], ["bulk-ai-describe", "describe"]].forEach(([id, kind]) => {
    document.getElementById(id).addEventListener("click", () => {
      if (selected.size === 0 || !window.aiLive) return;
      window.aiLive.enqueue(Array.from(selected), kind);
    });
  });

  document.getElementById("bulk-rating-apply").addEventListener("click", async () => {
    const rating = document.getElementById("bulk-rating-select").value;
    if (!rating || selected.size === 0) return;
    const confirmed = await window.confirmDialog(
      `選択した${selected.size}件を "${rating}" として承認します。よろしいですか？`
    );
    if (!confirmed) return;
    try {
      const data = await postJson("/assets/bulk/confirm", {
        asset_ids: Array.from(selected),
        content_rating: rating,
      });
      window.showToast(`${data.updated}件を"${rating}"として承認しました`, "success");
      setTimeout(() => window.location.reload(), 600);
    } catch (err) {
      window.showToast(`一括承認に失敗しました: ${err.message}`, "error");
    }
  });
})();
