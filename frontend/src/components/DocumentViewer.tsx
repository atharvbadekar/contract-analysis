import React, { useEffect, useRef, useState } from 'react';
import * as pdfjsLib from 'pdfjs-dist';
import { ChevronLeft, ChevronRight, FileText, Search, ZoomIn, ZoomOut } from 'lucide-react';
import { Button } from './ui/Primitives';

// Configure PDF.js worker via CDN matching installed version to avoid bundling multi-MB worker chunks
pdfjsLib.GlobalWorkerOptions.workerSrc = `https://cdnjs.cloudflare.com/ajax/libs/pdf.js/${pdfjsLib.version}/pdf.worker.min.mjs`;

interface PageContent {
  page_number: number;
  text_content: string;
}

interface DocumentViewerProps {
  signedUrl?: string;
  mimeType?: string;
  pages: PageContent[];
  normalizedText: string;
  activePage: number;
  onPageChange: (page: number) => void;
  highlightedQuote?: string | null;
}

export const DocumentViewer: React.FC<DocumentViewerProps> = ({
  signedUrl,
  mimeType,
  pages,
  normalizedText,
  activePage,
  onPageChange,
  highlightedQuote,
}) => {
  const isPdf = mimeType === 'application/pdf' && Boolean(signedUrl);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [pdfDoc, setPdfDoc] = useState<any>(null);
  const [numPages, setNumPages] = useState<number>(pages.length || 1);
  const [scale, setScale] = useState<number>(1.15);
  const [searchQuery, setSearchQuery] = useState('');
  const [viewMode, setViewMode] = useState<'rendered' | 'text'>(isPdf ? 'rendered' : 'text');
  const [pdfError, setPdfError] = useState<string | null>(null);

  useEffect(() => {
    setViewMode(isPdf ? 'rendered' : 'text');
  }, [isPdf]);

  useEffect(() => {
    if (!isPdf || !signedUrl) return;
    let cancelled = false;
    setPdfError(null);
    pdfjsLib
      .getDocument(signedUrl)
      .promise.then((doc) => {
        if (cancelled) return;
        setPdfDoc(doc);
        setNumPages(doc.numPages);
      })
      .catch(() => {
        if (!cancelled) {
          setPdfError('PDF binary preview unavailable; showing extracted text view.');
          setViewMode('text');
        }
      });
    return () => {
      cancelled = true;
    };
  }, [isPdf, signedUrl]);

  useEffect(() => {
    if (!pdfDoc || viewMode !== 'rendered' || !canvasRef.current) return;
    let cancelled = false;
    const safePage = Math.max(1, Math.min(activePage, pdfDoc.numPages));
    pdfDoc.getPage(safePage).then((page: any) => {
      if (cancelled || !canvasRef.current) return;
      const viewport = page.getViewport({ scale });
      const canvas = canvasRef.current;
      const ctx = canvas.getContext('2d');
      if (!ctx) return;
      canvas.height = viewport.height;
      canvas.width = viewport.width;
      page.render({ canvasContext: ctx, viewport });
    });
    return () => {
      cancelled = true;
    };
  }, [pdfDoc, activePage, scale, viewMode]);

  const displayedText = (() => {
    if (pages.length > 0) {
      const found = pages.find((p) => p.page_number === activePage);
      return found ? found.text_content : pages[0]?.text_content || normalizedText;
    }
    return normalizedText;
  })();

  const renderHighlightedText = (text: string) => {
    const term = highlightedQuote?.trim() || searchQuery.trim();
    if (!term || term.length < 4) return <pre className="whitespace-pre-wrap font-sans text-xs leading-6">{text}</pre>;

    const lowerText = text.toLowerCase();
    const lowerTerm = term.toLowerCase();
    let idx = lowerText.indexOf(lowerTerm);
    let matchLen = term.length;

    // Fallback to first 45 chars if whitespace normalized
    if (idx === -1 && lowerTerm.length > 45) {
      const prefix = lowerTerm.slice(0, 45);
      idx = lowerText.indexOf(prefix);
      matchLen = prefix.length;
    }

    if (idx === -1) {
      return <pre className="whitespace-pre-wrap font-sans text-xs leading-6">{text}</pre>;
    }

    return (
      <pre className="whitespace-pre-wrap font-sans text-xs leading-6">
        {text.slice(0, idx)}
        <mark className="bg-[#7C3AED]/30 text-violet-200 px-1 py-0.5 rounded border border-[#7C3AED]/50">
          {text.slice(idx, idx + matchLen)}
        </mark>
        {text.slice(idx + matchLen)}
      </pre>
    );
  };

  return (
    <div className="flex flex-col h-full aegis-card p-0 overflow-hidden">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5 border-b border-slate-200 dark:border-[#253249] bg-slate-50 dark:bg-[#0D1424]">
        <div className="flex items-center gap-1.5">
          {isPdf && (
            <Button
              size="sm"
              variant={viewMode === 'rendered' ? 'primary' : 'outline'}
              onClick={() => setViewMode('rendered')}
            >
              PDF View
            </Button>
          )}
          <Button
            size="sm"
            variant={viewMode === 'text' ? 'primary' : 'outline'}
            onClick={() => setViewMode('text')}
          >
            <FileText className="h-3.5 w-3.5" />
            Extracted Text
          </Button>
        </div>

        <div className="flex items-center gap-1.5">
          <div className="relative">
            <Search className="h-3.5 w-3.5 absolute left-2 top-2 text-slate-400" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Find in page..."
              className="pl-7 pr-2 py-1 text-xs rounded-md bg-white dark:bg-[#111827] border border-slate-300 dark:border-[#253249] focus:outline-none focus:ring-1 focus:ring-[#7C3AED]"
            />
          </div>

          {viewMode === 'rendered' && (
            <>
              <Button size="sm" variant="outline" onClick={() => setScale((s) => Math.max(0.6, s - 0.15))} aria-label="Zoom out">
                <ZoomOut className="h-3.5 w-3.5" />
              </Button>
              <span className="text-xs px-1">{Math.round(scale * 100)}%</span>
              <Button size="sm" variant="outline" onClick={() => setScale((s) => Math.min(2.2, s + 0.15))} aria-label="Zoom in">
                <ZoomIn className="h-3.5 w-3.5" />
              </Button>
            </>
          )}

          {pages.length > 0 && (
            <div className="flex items-center gap-1 ml-1">
              <Button
                size="sm"
                variant="outline"
                disabled={activePage <= 1}
                onClick={() => onPageChange(activePage - 1)}
                aria-label="Previous page"
              >
                <ChevronLeft className="h-3.5 w-3.5" />
              </Button>
              <span className="text-xs px-1.5">
                {activePage} / {numPages}
              </span>
              <Button
                size="sm"
                variant="outline"
                disabled={activePage >= numPages}
                onClick={() => onPageChange(activePage + 1)}
                aria-label="Next page"
              >
                <ChevronRight className="h-3.5 w-3.5" />
              </Button>
            </div>
          )}
        </div>
      </div>

      {/* Verified Citation Banner */}
      {highlightedQuote && (
        <div className="px-3 py-2 bg-[#14B8A6]/10 border-b border-[#14B8A6]/30 text-xs flex items-start gap-2">
          <span className="font-semibold text-[#14B8A6] shrink-0">Verified Quote:</span>
          <span className="italic text-slate-700 dark:text-slate-200 line-clamp-2">"{highlightedQuote}"</span>
        </div>
      )}

      {pdfError && (
        <div className="px-3 py-1.5 bg-amber-500/10 text-amber-400 text-xs border-b border-amber-500/20">
          {pdfError}
        </div>
      )}

      {/* Document Body */}
      <div className="flex-1 overflow-auto p-4 bg-slate-100 dark:bg-[#080D19]/70">
        {viewMode === 'rendered' && isPdf ? (
          <div className="flex flex-col items-center">
            <canvas ref={canvasRef} className="shadow-lg rounded bg-white max-w-full" />
            {highlightedQuote && (
              <p className="mt-2 text-[11px] text-slate-400">
                Navigated to Page {activePage}. Switch to "Extracted Text" to inspect inline text highlighting.
              </p>
            )}
          </div>
        ) : (
          <div className="aegis-card p-4 text-slate-800 dark:text-slate-200">
            {renderHighlightedText(displayedText || 'No text available.')}
          </div>
        )}
      </div>
    </div>
  );
};
