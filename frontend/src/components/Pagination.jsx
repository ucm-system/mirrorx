import { CaretLeft, CaretRight } from '@phosphor-icons/react';

/**
 * Pagination component for navigating through task lists.
 * Displays page buttons, jump input, and page size selector.
 */
export default function Pagination({ pagination, onPageChange, onPageSizeChange }) {
  const { page, pageSize, total } = pagination;
  const totalPages = Math.ceil(total / pageSize);

  // Don't render if no data or only one page
  if (total === 0 || totalPages <= 1) return null;

  const startItem = (page - 1) * pageSize + 1;
  const endItem = Math.min(page * pageSize, total);

  const canPrev = page > 1;
  const canNext = page < totalPages;

  // Calculate page range (show up to 5 page buttons)
  const getPageRange = () => {
    let start = Math.max(1, page - 2);
    let end = Math.min(totalPages, start + 4);
    if (end - start < 4) {
      start = Math.max(1, end - 4);
    }
    return { start, end };
  };

  const { start, end } = getPageRange();
  const pages = [];
  for (let i = start; i <= end; i++) {
    pages.push(i);
  }

  const handlePageInput = (e) => {
    if (e.key === 'Enter') {
      const value = parseInt(e.target.value, 10);
      if (value >= 1 && value <= totalPages) {
        onPageChange(value);
        e.target.value = '';
      }
    }
  };

  return (
    <div className="pagination">
      {/* Left: Data range info */}
      <div className="pagination-info">
        <span className="pagination-range">
          显示 {startItem}-{endItem} 条，共 {total} 条
        </span>
      </div>

      {/* Center: Page controls */}
      <div className="pagination-controls">
        {/* Previous page */}
        <button
          className="btn btn-ghost btn-sm pagination-btn"
          onClick={() => onPageChange(page - 1)}
          disabled={!canPrev}
          title="上一页"
        >
          <CaretLeft size={14} weight="bold" />
        </button>

        {/* First page (if not in range) */}
        {start > 1 && (
          <>
            <button
              className="btn btn-ghost btn-sm pagination-btn"
              onClick={() => onPageChange(1)}
            >
              1
            </button>
            {start > 2 && <span className="pagination-ellipsis">...</span>}
          </>
        )}

        {/* Page number buttons */}
        {pages.map((p) => (
          <button
            key={p}
            className={`btn btn-sm pagination-btn ${p === page ? 'pagination-btn-active' : 'btn-ghost'}`}
            onClick={() => onPageChange(p)}
          >
            {p}
          </button>
        ))}

        {/* Last page (if not in range) */}
        {end < totalPages && (
          <>
            {end < totalPages - 1 && <span className="pagination-ellipsis">...</span>}
            <button
              className="btn btn-ghost btn-sm pagination-btn"
              onClick={() => onPageChange(totalPages)}
            >
              {totalPages}
            </button>
          </>
        )}

        {/* Next page */}
        <button
          className="btn btn-ghost btn-sm pagination-btn"
          onClick={() => onPageChange(page + 1)}
          disabled={!canNext}
          title="下一页"
        >
          <CaretRight size={14} weight="bold" />
        </button>

        {/* Jump to page input */}
        <div className="pagination-jump">
          <span>跳至</span>
          <input
            type="number"
            className="pagination-input"
            placeholder={String(page)}
            onKeyDown={handlePageInput}
            min={1}
            max={totalPages}
          />
          <span>页</span>
        </div>
      </div>

      {/* Right: Page size selector */}
      <div className="pagination-size">
        <select
          className="pagination-select"
          value={pageSize}
          onChange={(e) => onPageSizeChange(parseInt(e.target.value, 10))}
        >
          <option value={20}>20 条/页</option>
          <option value={50}>50 条/页</option>
          <option value={100}>100 条/页</option>
          <option value={200}>200 条/页</option>
        </select>
      </div>
    </div>
  );
}